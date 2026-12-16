import os

_REQUIRED = ["ACCOUNT", "USER", "ROLE", "WAREHOUSE", "DATABASE", "PRIVATE_KEY_PATH"]


def snowflake_params(env=None):
    """Same shape as spark.snowflake_load.connection_params, kept separate so the API image
    does not need PySpark. Names only in errors: one value is a path to a private key."""
    env = os.environ if env is None else env
    missing = [f"SNOWFLAKE_{k}" for k in _REQUIRED if not env.get(f"SNOWFLAKE_{k}")]
    if missing:
        raise RuntimeError(f"missing Snowflake settings: {', '.join(missing)}")
    return dict(account=env["SNOWFLAKE_ACCOUNT"], user=env["SNOWFLAKE_USER"], role=env["SNOWFLAKE_ROLE"],
                warehouse=env["SNOWFLAKE_WAREHOUSE"], database=env["SNOWFLAKE_DATABASE"],
                private_key_file=env["SNOWFLAKE_PRIVATE_KEY_PATH"],
                session_parameters={"TIMEZONE": "UTC"})   # the account default is Los Angeles
