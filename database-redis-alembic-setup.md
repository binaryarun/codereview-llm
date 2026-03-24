# Database, Redis and Alembic Setup

> **Stack:** PostgreSQL · Redis · Alembic · SQLAlchemy  
> **Estimated time:** 50 minutes

---

## PostgreSQL Setup

**Install PostgreSQL**
```bash
sudo apt update
sudo apt install postgresql postgresql-contrib -y
```

**Start and enable the service**
```bash
sudo systemctl start postgresql
sudo systemctl enable postgresql
```

**Verify it is running**
```bash
sudo systemctl status postgresql
```

**Create the database and user**
```bash
sudo -u postgres psql
```

Inside the PostgreSQL shell:
```sql
CREATE USER coderev_user WITH PASSWORD 'yourpassword';
CREATE DATABASE coderev OWNER coderev_user;
GRANT ALL PRIVILEGES ON DATABASE coderev TO coderev_user;
\q
```

**Verify you can connect**
```bash
psql -U coderev_user -d coderev -h localhost
# Should drop you into the coderev database prompt
\q
```

---

## Redis Setup

**Install Redis**
```bash
sudo apt install redis-server -y
```

**Set the memory cap before starting — do this first**
```bash
sudo nano /etc/redis/redis.conf
```

Find and update these two lines:
```conf
maxmemory 2gb
maxmemory-policy allkeys-lru
```

**Start and enable the service**
```bash
sudo systemctl start redis
sudo systemctl enable redis
```

**Verify it is running**
```bash
redis-cli ping
# Should return: PONG
```

---

## Package Setup

Before Alembic can import your models, Python needs to recognise `api` as a package. Do this first.

**Create `pyproject.toml` in your project root**
```toml
[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"

[project]
name = "coderev"
version = "0.1.0"

[tool.setuptools.packages.find]
include = ["api*"]
```

**Install the project as an editable package — run once only**
```bash
pip install -e . --break-system-packages
```

The `-e` flag means editable — any code changes are reflected immediately without reinstalling. You only ever run this once on initial setup.

Your project structure should now look like this:
```
coderev/
├── api/
│   ├── __init__.py        ← add this
│   ├── database.py
│   ├── models/
│   │   ├── __init__.py    ← add this
│   │   └── tables.py
│   └── main.py
├── .env
├── pyproject.toml         ← add this
└── requirements.txt
```

---

## Alembic Setup

**Install Alembic**
```bash
pip install alembic --break-system-packages
```

Add it to `requirements.txt`:
```
alembic==1.16.1
```

**Initialise Alembic from your project root**
```bash
cd /path/to/coderev
alembic init migrations
```

Your project structure now looks like this:
```
coderev/
├── api/
│   ├── __init__.py
│   ├── database.py
│   ├── models/
│   │   ├── __init__.py
│   │   └── tables.py
│   └── main.py
├── migrations/
│   ├── env.py          ← edit this
│   ├── script.py.mako
│   └── versions/       ← migration files go here
├── alembic.ini         ← strip this down
├── pyproject.toml
├── .env
└── requirements.txt
```

---

## Configure alembic.ini

Strip it down — no database URL, no credentials. Everything comes from `.env`:

```ini
[alembic]
script_location = migrations

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console
qualname =

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

---

## Configure migrations/env.py

Replace the entire file with this:

```python
import os
import sys

from logging.config import fileConfig
from pathlib import Path
from sqlalchemy import engine_from_config, pool
from alembic import context
from dotenv import load_dotenv


from api.database import Base
from api.models import tables  # noqa: F401 — registers all models with Base


load_dotenv()


# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
# Keep logging working if alembic.ini exists, skip if not
if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name)
    except Exception:
        pass

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.
# Override everything from .env — alembic.ini is not used for config
config.set_main_option("sqlalchemy.url", os.getenv("DATABASE_URL"))


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

```

---

## Configure .env

```env
DATABASE_URL=postgresql://coderev_user:yourpassword@localhost/coderev
API_KEY=dev-key-change-me
```

**Add `.env` to `.gitignore` — credentials never go into version control**
```bash
echo ".env" >> .gitignore
```


---

## Generate and Apply the Initial Migration

**Generate**
```bash
alembic revision --autogenerate -m "initial schema"
```

Open the generated file in `migrations/versions/` and verify it contains both tables. It should look like this:

```python
def upgrade() -> None:
    op.create_table(
        "review_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("diff_hash", sa.String(64), nullable=True),
        sa.Column("file_path", sa.String(500), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_jobs_diff_hash", "review_jobs", ["diff_hash"])
    op.create_index("idx_jobs_status", "review_jobs", ["status"])

    op.create_table(
        "review_results",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=False),
        sa.Column("line_start", sa.Integer(), nullable=True),
        sa.Column("line_end", sa.Integer(), nullable=True),
        sa.Column("severity", sa.String(20), nullable=True),
        sa.Column("category", sa.String(50), nullable=True),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["review_jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_results_job", "review_results", ["job_id"])


def downgrade() -> None:
    op.drop_index("idx_results_job", table_name="review_results")
    op.drop_table("review_results")
    op.drop_index("idx_jobs_status", table_name="review_jobs")
    op.drop_index("idx_jobs_diff_hash", table_name="review_jobs")
    op.drop_table("review_jobs")
```

> If the file is empty or missing tables, your models are not being imported correctly.
> Double check the `from api.models import tables` line in `env.py`.

**Apply**
```bash
alembic upgrade head
```

Expected output:
```
INFO  [alembic.runtime.migration] Running upgrade  -> a1b2c3d4e5f6, initial schema
```

---

## Verify Everything

**Check tables exist in PostgreSQL**
```bash
psql -U coderev_user -d codereview -h localhost -c "\dt"
```

Expected:
```
 Schema |      Name       | Type  |    Owner
--------+-----------------+-------+-------------
 public | alembic_version | table | coderev_user
 public | review_jobs     | table | coderev_user
 public | review_results  | table | coderev_user
```

**Check current migration version**
```bash
alembic current
```

Expected:
```
a1b2c3d4e5f6 (head)
```

---

## Future Schema Changes

Every change from here follows the same three steps:

```bash
# 1. Edit your ORM model in api/models/tables.py
# 2. Generate the migration
alembic revision --autogenerate -m "describe what changed"
# 3. Review the generated file in migrations/versions/
# 4. Apply it
alembic upgrade head
```

**Other useful commands**

```bash
# See which migration is currently applied
alembic current

# See full migration history
alembic history

# Apply one migration at a time
alembic upgrade +1

# Roll back the last migration
alembic downgrade -1

# Roll back everything
alembic downgrade base
```

## Rules Going Forward

- The app reads and writes data — it never changes the schema
- Alembic changes the schema — never touch tables manually in psql
- Every migration file gets committed to git alongside the code change that required it
- `.env` never gets committed to git

---

*Stack: PostgreSQL · Redis · Alembic 1.16.1 · SQLAlchemy 2.0.48*