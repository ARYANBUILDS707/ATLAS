import ast
from pathlib import Path

import atlas_science

FORBIDDEN = {"atlas_api", "atlas_evaluation", "fastapi", "starlette", "sqlalchemy", "geoalchemy2", "alembic", "psycopg"}


def test_package_imports_no_web_or_database_code():
    for path in Path(atlas_science.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not FORBIDDEN & {name.split(".")[0] for name in names}, path
