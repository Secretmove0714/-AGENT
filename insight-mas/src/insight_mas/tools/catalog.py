from __future__ import annotations

from pathlib import Path

from insight_mas.domain.errors import AccessDeniedError
from insight_mas.domain.models import (
    CatalogSpec,
    DatasetDefinition,
    DimensionDefinition,
    MetricDefinition,
    Principal,
    TableDefinition,
)


class CatalogTool:
    """Loads trusted semantic metadata and computes role-visible columns."""

    def __init__(self, catalog_path: Path | str, root_dir: Path | str) -> None:
        self.catalog_path = Path(catalog_path).resolve()
        self.root_dir = Path(root_dir).resolve()
        self.spec = CatalogSpec.model_validate_json(
            self.catalog_path.read_text(encoding="utf-8")
        )

    def get_dataset(self, source_id: str) -> DatasetDefinition:
        for dataset in self.spec.datasets:
            if dataset.source_id == source_id:
                return dataset
        raise KeyError(source_id)

    def get_table(self, dataset: DatasetDefinition, table_name: str) -> TableDefinition:
        for table in dataset.tables:
            if table.name == table_name:
                return table
        raise KeyError(table_name)

    @staticmethod
    def _role_allows(allowed_roles: list[str], roles: set[str]) -> bool:
        if not allowed_roles:
            return True
        return bool({role.lower() for role in allowed_roles} & roles)

    def allowed_columns(
        self, dataset: DatasetDefinition, principal: Principal
    ) -> dict[str, set[str]]:
        roles = {role.lower() for role in principal.roles}
        result: dict[str, set[str]] = {}
        for table in dataset.tables:
            visible = {
                column.name
                for column in table.columns
                if self._role_allows(column.allowed_roles, roles)
            }
            if visible:
                result[table.name] = visible
        return result

    def allowed_tables(
        self, dataset: DatasetDefinition, principal: Principal
    ) -> dict[str, set[str]]:
        return {
            f"{dataset.schema_name}.{table_name}": columns
            for table_name, columns in self.allowed_columns(
                dataset, principal
            ).items()
        }

    def ensure_metric_allowed(
        self,
        dataset: DatasetDefinition,
        metric: MetricDefinition,
        principal: Principal,
    ) -> None:
        roles = {role.lower() for role in principal.roles}
        if not self._role_allows(metric.allowed_roles, roles):
            raise AccessDeniedError(f"当前账号无权使用指标「{metric.name}」。")
        table = self.get_table(dataset, metric.table)
        visible = self.allowed_columns(dataset, principal).get(table.name, set())
        column_names = {column.name for column in table.columns}
        missing_in_catalog = set(metric.required_columns) - column_names
        if missing_in_catalog:
            raise ValueError(
                f"metric {metric.key!r} references unknown columns: {sorted(missing_in_catalog)}"
            )
        if set(metric.required_columns) - visible:
            raise AccessDeniedError(f"当前账号无权读取指标「{metric.name}」所需的字段。")

    def ensure_required_columns_allowed(
        self,
        dataset: DatasetDefinition,
        table_name: str,
        required_columns: list[str],
        principal: Principal,
        *,
        label: str,
    ) -> None:
        visible = self.allowed_columns(dataset, principal).get(table_name, set())
        table = self.get_table(dataset, table_name)
        known = {column.name for column in table.columns}
        if set(required_columns) - known:
            raise ValueError(f"{label!r} references unknown columns")
        if set(required_columns) - visible:
            raise AccessDeniedError(f"当前账号无权访问「{label}」所需的字段。")

    def ensure_dimension_allowed(
        self,
        dataset: DatasetDefinition,
        dimension: DimensionDefinition,
        principal: Principal,
    ) -> None:
        roles = {role.lower() for role in principal.roles}
        if not self._role_allows(dimension.allowed_roles, roles):
            raise AccessDeniedError(f"当前账号无权按「{dimension.name}」分组。")
        self.ensure_required_columns_allowed(
            dataset,
            dimension.table,
            dimension.required_columns,
            principal,
            label=dimension.name,
        )

