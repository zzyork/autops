"""AI 命令的有限语法：仅接受可逐项分类的命令，不执行任意脚本。"""

import re
import shlex
from pathlib import PurePosixPath
from typing import Literal

CommandKind = Literal["read", "modify"]
SNAPSHOT_FLAGS = {
    "free": "bkmghtw", "uptime": "ps", "uname": "asnrvmpio", "who": "abuqHT",
    "whoami": "", "pwd": "LP", "id": "ugGnrz", "lscpu": "J", "vmstat": "swa",
    "iostat": "cdhkmtxz", "pidstat": "durw", "ps": "aefxl", "timedatectl": "",
    "systemd-detect-virt": "",
}
FILE_FLAGS = {"cat": "bnstAv", "wc": "clmwL", "ls": "laAhdintSrF1", "stat": "Lf",
              "df": "ahHiTkPm", "du": "shxkm", "head": "qv", "tail": "qv"}
BLOCK_COLUMNS = {"NAME", "KNAME", "PATH", "TYPE", "SIZE", "FSTYPE", "LABEL", "UUID", "RO", "MOUNTPOINT", "MOUNTPOINTS"}
MOUNT_COLUMNS = {"TARGET", "SOURCE", "FSTYPE", "LABEL", "UUID", "SIZE", "USED", "AVAIL", "USE%"}
READ_GUIDE = (
    "可用快照：" + "、".join(SNAPSHOT_FLAGS) + "。文件：" + "、".join(FILE_FLAGS)
    + "，使用绝对路径，head/tail -n 1至1000。findmnt -M /挂载点 或 -S /dev/sr0，"
    "lsblk -n -o LABEL /dev/sr0（按实际源替换设备），lsof -nP +f -- /挂载点，"
    "fuser -vmM /挂载点（非零含义不确定）。rpm -q 包名、-qf 路径，dpkg-query -W 包名、-S 路径。"
    "docker stats --no-stream、logs --tail 100 容器、inspect --format '{{json .Mounts}}' 容器。"
)


def _path(value: str) -> bool:
    path = PurePosixPath(value)
    return (path.is_absolute() and ".." not in path.parts and not value.startswith("//")
            and not re.search(r"(?:^|/)(?:\.ssh|\.aws|\.gnupg|\.env[^/]*|shadow|gshadow|environ|mem|fd|private|keys?)(?:/|$)|\.(pem|key|p12)$", value, re.I))


def _flags(args: list[str], flags: str) -> bool:
    return all(flags and re.fullmatch(f"-[{flags}]+", arg) for arg in args)


def _read_allowed(program: str, args: list[str]) -> bool:
    if program == "ps" and args in (["aux"], ["ax"]):
        return True
    if program == "ps" and len(args) == 3 and args[:2] == ["-e", "-o"]:
        return set(args[2].split(",")) <= {"pid", "ppid", "user", "comm", "etime", "stat", "pcpu", "pmem", "rss"}
    if program in SNAPSHOT_FLAGS:
        return _flags(args, SNAPSHOT_FLAGS[program])
    if program in FILE_FLAGS:
        if program in ("head", "tail") and len(args) >= 2 and args[0] == "-n":
            if not re.fullmatch(r"[1-9]\d{0,2}|1000", args[1]):
                return False
            args = args[2:]
        paths = [arg for arg in args if not arg.startswith("-")]
        if program == "du" and any(p in ("/", "/proc", "/dev", "/sys") for p in paths):
            return False
        if program in ("cat", "head", "tail", "wc") and any(p.startswith(("/dev/", "/sys/")) for p in paths):
            return False
        return ((bool(paths) or program in ("ls", "df")) and len(paths) <= 10 and all(map(_path, paths))
                and _flags([arg for arg in args if arg.startswith("-")], FILE_FLAGS[program]))
    if program == "grep":
        return (len(args) >= 2 and _flags(args[:-2], "Finvcw") and not args[-2].startswith("-")
                and _path(args[-1]) and not args[-1].startswith("/dev/"))
    if program == "cut":
        return (len(args) == 3 and not args[2].startswith("/dev/") and _path(args[2])
                and bool(re.fullmatch(r"-d.", args[0]) and re.fullmatch(r"-f[1-9]\d?", args[1])))
    if program in ("lsblk", "findmnt"):
        columns = BLOCK_COLUMNS if program == "lsblk" else MOUNT_COLUMNS
        if "-o" in args:
            pos = args.index("-o")
            if pos + 1 >= len(args) or not set(args[pos + 1].split(",")) <= columns:
                return False
            args = args[:pos] + args[pos + 2:]
        if program == "findmnt":
            return (len(args) == 2 and args[0] in ("-M", "-S", "-T", "--mountpoint", "--source", "--target")
                    and _path(args[1]))
        if args and re.fullmatch(r"/dev/[a-zA-Z0-9_.-]+", args[-1]):
            args = args[:-1]
        return _flags(args, "aflnprJb")
    if program in ("lsof", "fuser"):
        if not args or not _path(args[-1]) or str(PurePosixPath(args[-1])) == "/":
            return False
        if program == "lsof":
            return args[:-1] in ([], ["--"], ["-nP"], ["-nP", "--"], ["-nP", "+f", "--"])
        return args[:-1] in ([], ["-v"], ["-mM"], ["-vmM"], ["-v", "-m", "-M"])
    if program in ("rpm", "dpkg-query") and len(args) == 2:
        package, owner = ("-q", "-qf") if program == "rpm" else ("-W", "-S")
        return (args[0] == package and bool(re.fullmatch(r"[A-Za-z0-9][\w.+:-]*", args[1]))
                or args[0] == owner and _path(args[1]))
    return False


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
    if _read_allowed(program, args):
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
                if option in ("-n", "--lines") and not re.fullmatch(r"[1-9]\d{0,2}|1000", args[index + 1]):
                    raise ValueError("日志行数须在 1 至 1000 之间")
                if option in ("-o", "--output") and args[index + 1] not in ("short", "short-iso", "short-precise", "cat", "json", "json-pretty"):
                    raise ValueError("日志输出格式不在允许范围内")
                index += 2
            elif option in flags or re.fullmatch(r"-n(?:[1-9]\d{0,2}|1000)", option):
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
                and (len(remaining) == 1 or len(remaining) == 2 and remaining[1] in ("show", "list"))):
            return "read"
    if program == "docker" and args:
        if args[0] in ("stop", "restart", "kill", "rm", "rmi", "prune", "system", "volume", "container", "image", "compose"):
            raise ValueError("可能停止或删除资源的容器操作禁止形成计划或执行")
        if args in (["ps"], ["ps", "-a"], ["images"], ["version"], ["info"], ["stats", "--no-stream"]):
            return "read"
        target = re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args[-1])
        if target and args[:-1] == ["stats", "--no-stream"]:
            return "read"
        if target and len(args) == 4 and args[:2] == ["logs", "--tail"] and re.fullmatch(r"[1-9]\d{0,2}|1000", args[2]):
            return "read"
        if target and len(args) == 4 and args[:2] == ["inspect", "--format"] and args[2] in (
                "{{json .Mounts}}", "{{.State.Status}}", "{{.Config.Image}}", "{{.State.Pid}}"):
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
