"""AI 命令的有限语法：仅接受可逐项分类的命令，不执行任意脚本。"""

import re
import shlex
from pathlib import PurePosixPath
from typing import Literal

CommandKind = Literal["read", "modify"]
READ_COMMANDS = {
    "cat", "head", "tail", "wc", "grep", "cut", "ls", "stat", "df", "du",
    "free", "uptime", "uname", "ps", "who", "whoami", "id", "pwd", "lsblk", "lscpu",
}
SYSTEMCTL_READ = {"status", "show", "cat", "is-active", "is-enabled", "is-failed",
                  "list-units", "list-unit-files", "list-jobs", "list-dependencies"}
SYSTEMCTL_MODIFY = {"enable", "daemon-reload"}
DESTRUCTIVE = {"rm", "rmdir", "unlink", "shred", "truncate", "dd", "mkfs", "wipefs",
               "kill", "killall", "pkill", "shutdown", "reboot", "halt", "poweroff", "init"}
SYSTEMCTL_FORBIDDEN = {"stop", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart",
                       "reload-or-try-restart", "disable", "mask", "kill", "reboot", "poweroff",
                       "halt", "suspend", "hibernate", "hybrid-sleep", "rescue", "emergency", "isolate"}


def _classify(argv: list[str]) -> CommandKind:
    if argv[0] in ("sudo", "/usr/bin/sudo", "/bin/sudo"):
        if len(argv) < 3 or argv[1] != "-n":
            raise ValueError("sudo 必须使用 -n，禁止交互或切换环境")
        argv = argv[2:]
        if argv[0] == "--":
            argv = argv[1:]
        if not argv:
            raise ValueError("缺少实际命令")
    path = PurePosixPath(argv[0])
    if "/" in argv[0] and str(path.parent) not in ("/bin", "/usr/bin", "/sbin", "/usr/sbin"):
        raise ValueError("禁止执行自定义程序或脚本")
    program, args = path.name, argv[1:]
    if program in DESTRUCTIVE or program.startswith("mkfs."):
        raise ValueError("破坏性命令禁止形成计划或执行")
    if program in READ_COMMANDS:
        return "read"
    if program == "hostname" and all(arg in ("-f", "-s", "-I", "-i", "--fqdn", "--short", "--all-ip-addresses") for arg in args):
        return "read"
    if program == "ss" and all(re.fullmatch(r"-[antulpoxrs46H]+", arg) for arg in args):
        return "read"
    if program == "systemctl" and args:
        action, options = args[0], args[1:]
        if action in SYSTEMCTL_FORBIDDEN or any(arg in ("--now", "--force", "-f") for arg in options):
            raise ValueError("停止、重启、删除及其他破坏性操作禁止形成计划或执行")
        if any(arg.startswith("-") and arg not in ("--no-pager", "--full", "-l", "--all", "-a", "--quiet", "-q")
               and not arg.startswith(("--property=", "--type=", "--state=")) for arg in options):
            raise ValueError("systemctl 参数不在允许范围内")
        if action in SYSTEMCTL_READ:
            return "read"
        if action in SYSTEMCTL_MODIFY:
            units = [arg for arg in options if not arg.startswith("-")]
            if action != "daemon-reload" and (not units or any(
                    not re.fullmatch(r"[A-Za-z0-9_.@:-]+\.service", unit)
                    or re.search(r"(?:^|[-_.@])(shutdown|poweroff|reboot|halt|kexec|sleep|suspend|hibernate|rescue|emergency|exit)(?:[-_.@]|$)", unit)
                    for unit in units)):
                raise ValueError("修改仅支持明确的普通 .service 单元，禁止系统目标及破坏性服务")
            return "modify"
    if program == "journalctl":
        # 只允许读取选项；维护、清空及写入选项不进入执行路径。
        value_options = {"-u", "--unit", "-n", "--lines", "-p", "--priority", "--since", "--until", "-o", "--output"}
        flags = {"--no-pager", "--no-hostname", "-x", "-e", "-r", "--reverse", "--utc", "-k", "--dmesg", "--list-boots", "--disk-usage"}
        index = 0
        while index < len(args):
            option = args[index]
            if option in value_options and index + 1 < len(args) and not args[index + 1].startswith("-"):
                if option in ("-o", "--output") and args[index + 1] not in ("short", "short-iso", "short-precise", "cat", "json", "json-pretty"):
                    raise ValueError("日志输出格式不在允许范围内")
                index += 2
            elif option in flags or re.fullmatch(r"-n\d+", option):
                index += 1
            elif option == "-b":
                index += 1
                if index < len(args) and re.fullmatch(r"[+-]?\d+|[a-fA-F0-9]{32}|all", args[index]):
                    index += 1
            else:
                raise ValueError("journalctl 仅允许读取日志")
        return "read"
    if program == "ip":
        remaining = [arg for arg in args if arg not in ("-j", "-json", "-br", "-brief", "-4", "-6", "-o", "-s")]
        if (remaining and remaining[0] in ("a", "addr", "address", "link", "route", "neigh")
                and (len(remaining) == 1 or remaining[1] in ("show", "list"))):
            return "read"
    if program == "docker" and args:
        if args[0] in ("stop", "restart", "kill", "rm", "rmi", "prune", "system", "volume", "container", "image", "compose"):
            raise ValueError("可能停止或删除资源的容器操作禁止形成计划或执行")
        if args[0] in ("ps", "images", "inspect", "logs", "stats", "version", "info"):
            return "read"
    if program in ("mkdir", "touch", "chmod", "chown"):
        return "modify"
    raise ValueError("命令无法可靠分类；请使用受支持的单命令，禁止脚本、解释器及间接执行")


def validate_command(command: str) -> tuple[CommandKind, str]:
    """分类并重建命令，所有参数均作为字面量，避免 shell 展开绕过策略。"""
    if any(char in command for char in "\n\r$`"):
        raise ValueError("禁止多行脚本、变量展开及命令替换")
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;<>()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
    if not tokens:
        raise ValueError("命令不能为空")
    if any(token and all(char in "|&;<>()" for char in token) for token in tokens):
        raise ValueError("禁止管道、重定向、后台执行、命令串联及子 shell；请拆为独立步骤")
    return _classify(tokens), shlex.join(tokens)
