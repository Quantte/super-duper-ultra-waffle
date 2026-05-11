def quote_env_value(value: str) -> str:
    if value == "":
        return '""'
    safe_chars = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./:-")
    if all(char in safe_chars for char in value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def render_env(secrets: dict[str, str]) -> str:
    return (
        "\n".join(f"{key}={quote_env_value(value)}" for key, value in sorted(secrets.items()))
        + "\n"
    )
