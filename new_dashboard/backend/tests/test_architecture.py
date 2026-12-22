"""
Architecture and Data-Separation Guardrail Tests.

Enforces:
1. app/api/, app/routes/ (if present), and app/services/ NEVER import pymongo/motor
   or call get_database()/get_client() directly — they must go through repositories.
2. No code path in app/api/, app/services/, or app/repositories/ writes to market_prices.
3. AuditRepository exposes zero update/delete/replace/drop methods.
4. PublicPriceRepository exposes zero write methods.
5. UserRepository exposes no list_all / list_users method.
"""
import ast
from pathlib import Path

from app.repositories import AuditRepository, PublicPriceRepository, UserRepository

APP_DIR = Path(__file__).resolve().parents[1] / "app"
BOUNDARY_DIRS = ("api", "routes", "services", "auth", "middleware")
FORBIDDEN_IMPORTS = ("pymongo", "motor", "bson")
FORBIDDEN_CALLS = ("get_database", "get_client")
WRITE_METHOD_SUBSTRINGS = (
    "insert",
    "update",
    "delete",
    "replace",
    "upsert",
    "save",
    "bulk_write",
    "drop",
    "create_index",
    "write",
    "remove",
)


def _iter_python_files(rel_dirs):
    for rel in rel_dirs:
        target = APP_DIR / rel
        if not target.exists():
            continue
        for py_file in target.rglob("*.py"):
            yield py_file


def test_api_routes_services_do_not_import_db_drivers_directly():
    violations = []
    for py_file in _iter_python_files(BOUNDARY_DIRS):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in FORBIDDEN_IMPORTS:
                        violations.append(f"{py_file}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    violations.append(f"{py_file}: from {node.module} import ...")
            elif isinstance(node, ast.Call):
                func_name = None
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                if func_name in FORBIDDEN_CALLS:
                    violations.append(f"{py_file}: direct call to {func_name}()")

    assert not violations, "Direct DB driver access outside repositories:\n" + "\n".join(violations)


def test_audit_repository_is_insert_only():
    public_methods = [m for m in dir(AuditRepository) if not m.startswith("_")]
    bad = [
        m
        for m in public_methods
        if any(tok in m.lower() for tok in ("update", "delete", "replace", "upsert", "drop", "remove", "bulk"))
    ]
    assert not bad, f"AuditRepository must not expose mutation methods: {bad}"
    assert "append" in public_methods


def test_public_price_repository_is_read_only():
    public_methods = [m for m in dir(PublicPriceRepository) if not m.startswith("_")]
    bad = [
        m
        for m in public_methods
        if any(tok in m.lower() for tok in WRITE_METHOD_SUBSTRINGS)
    ]
    assert not bad, f"PublicPriceRepository must be read-only, found: {bad}"


def test_user_repository_has_no_list_all():
    public_methods = [m for m in dir(UserRepository) if not m.startswith("_")]
    bad = [m for m in public_methods if "list" in m.lower() or "all" in m.lower()]
    assert not bad, f"UserRepository must not expose list-all methods: {bad}"


def test_no_customer_layer_code_writes_to_market_prices():
    """Confirm no module in api/, routes/, services/, or repositories/ writes to market_prices."""
    violations = []
    # 1. Inspect price_repository.py AST for any write method call on self._collection
    price_repo = APP_DIR / "repositories" / "price_repository.py"
    tree = ast.parse(price_repo.read_text(encoding="utf-8"), filename=str(price_repo))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if any(tok in node.func.attr.lower() for tok in WRITE_METHOD_SUBSTRINGS):
                violations.append(f"{price_repo}: calls {node.func.attr}()")

    # 2. Scan api/, routes/, services/, and other repositories for any reference to 'market_prices'
    for py_file in _iter_python_files(("api", "routes", "services", "repositories")):
        if py_file == price_repo:
            continue
        source = py_file.read_text(encoding="utf-8")
        if "market_prices" in source:
            violations.append(f"{py_file}: unexpected reference to market_prices")

    assert not violations, "Customer-facing layer touches/writes market_prices:\n" + "\n".join(violations)


def test_default_deny_every_route_declares_auth_or_explicit_public_marker():
    """
    Default-deny guardrail: every FastAPI route must explicitly declare either
    require_role(...) or allow_public so no unprotected route can be added silently.
    """
    from fastapi.routing import APIRoute
    from app.main import app
    from app.schemas import UserRole

    framework_paths = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    missing_security = []
    admin_violations = []

    for route in app.routes:
        if not isinstance(route, APIRoute) or route.path in framework_paths:
            continue

        dep_calls = [dep.call for dep in route.dependant.dependencies]
        is_public = any(getattr(call, "_is_public_route_marker", False) for call in dep_calls)
        role_sets = [getattr(call, "_required_roles", None) for call in dep_calls]
        role_sets = [rs for rs in role_sets if rs is not None]

        if not is_public and not role_sets:
            missing_security.append(f"{sorted(route.methods)} {route.path}")

        if route.path.startswith("/admin"):
            if is_public or not role_sets:
                admin_violations.append(f"{sorted(route.methods)} {route.path}: missing require_role")
            for rs in role_sets:
                if UserRole.CUSTOMER in rs:
                    admin_violations.append(f"{sorted(route.methods)} {route.path}: allows CUSTOMER")

    assert not missing_security, f"Routes missing require_role or allow_public: {missing_security}"
    assert not admin_violations, f"Admin route RBAC violations: {admin_violations}"
