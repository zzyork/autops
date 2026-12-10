from sqlalchemy import Engine, inspect, text

from ...inspection_models import InspectionAIReport, InspectionCheckRun, InspectionHostRun, InspectionTask


def migrate_inspections(engine: Engine) -> None:
    """幂等创建巡检表，保留既有资产、凭据和连接记录。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        for table in (InspectionTask.__table__, InspectionHostRun.__table__, InspectionCheckRun.__table__, InspectionAIReport.__table__):
            table.create(connection, checkfirst=True)
        columns = {column["name"] for column in inspect(connection).get_columns("inspection_host_runs")}
        if "asset_created_at" not in columns:
            connection.execute(text("ALTER TABLE inspection_host_runs ADD COLUMN asset_created_at DATETIME"))
