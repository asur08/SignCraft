"""Engine, sessions and the fail-closed tenant isolation hook."""

import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import Table, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, scoped_session, sessionmaker, with_loader_criteria
from sqlalchemy.sql import visitors

SYSTEM = object()
_scope: ContextVar = ContextVar("tenant_scope", default=None)


class TenantContextMissing(RuntimeError):
    pass


class TenantMismatch(RuntimeError):
    pass


class Base(DeclarativeBase):
    pass


SessionFactory = sessionmaker(expire_on_commit=False)
db = scoped_session(SessionFactory)


def init_engine(url: str):
    engine = create_engine(url, pool_pre_ping=True)
    db.remove()
    SessionFactory.configure(bind=engine)
    return engine


@contextmanager
def tenant_scope(tenant_id):
    token = _scope.set(tenant_id if tenant_id is SYSTEM else uuid.UUID(str(tenant_id)))
    try:
        yield
    finally:
        _scope.reset(token)


def system_scope():
    return tenant_scope(SYSTEM)


def current_tenant_id() -> uuid.UUID:
    tid = _scope.get()
    if tid is None or tid is SYSTEM:
        raise TenantContextMissing("No tenant in scope")
    return tid


def push_tenant(tenant_id):
    return _scope.set(uuid.UUID(str(tenant_id)))


def pop_tenant(token):
    _scope.reset(token)


@event.listens_for(Session, "do_orm_execute")
def _filter_by_tenant(state):
    from .models import TenantScoped

    scope = _scope.get()
    if scope is SYSTEM or state.is_column_load:
        return
    if scope is None:
        # Walk the whole statement, so count(), EXISTS and subqueries fail closed too.
        for node in visitors.iterate(state.statement):
            if isinstance(node, Table) and "tenant_id" in node.c:
                raise TenantContextMissing(f"{node.name} queried outside tenant_scope()")
        return
    state.statement = state.statement.options(
        with_loader_criteria(TenantScoped, lambda cls: cls.tenant_id == scope, include_aliases=True)
    )


@event.listens_for(Session, "before_flush")
def _stamp_tenant(session, _ctx, _instances):
    from .models import TenantScoped

    scope = _scope.get()
    for obj in (*session.new, *session.dirty, *session.deleted):
        if not isinstance(obj, TenantScoped):
            continue
        if scope is None:
            raise TenantContextMissing("Tenant row written outside tenant_scope()")
        if scope is SYSTEM:
            if obj.tenant_id is None:
                raise TenantContextMissing("System writes must set tenant_id")
        elif obj.tenant_id is None:
            obj.tenant_id = scope
        elif obj.tenant_id != scope:
            raise TenantMismatch(f"{type(obj).__name__} belongs to another tenant")
