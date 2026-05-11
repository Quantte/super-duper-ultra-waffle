from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml


def _inject_environment(environment: Any, secrets: dict[str, str]) -> Any:
    if isinstance(environment, dict):
        injected = deepcopy(environment)
        for key, value in list(injected.items()):
            if key in secrets and value in (None, ""):
                injected[key] = secrets[key]
        return injected

    if isinstance(environment, list):
        injected_list = []
        for item in environment:
            if not isinstance(item, str):
                injected_list.append(item)
                continue
            if "=" in item:
                key, value = item.split("=", 1)
                injected_list.append(
                    f"{key}={secrets[key]}" if key in secrets and value == "" else item
                )
            else:
                injected_list.append(f"{item}={secrets[item]}" if item in secrets else item)
        return injected_list

    return environment


def inject_compose(compose_path: Path, secrets: dict[str, str]) -> str:
    data = yaml.safe_load(compose_path.read_text())
    if not isinstance(data, dict):
        raise ValueError("Compose file must contain a YAML object")

    services = data.get("services")
    if not isinstance(services, dict):
        raise ValueError("Compose file must contain a services object")

    output = deepcopy(data)
    for service in output["services"].values():
        if not isinstance(service, dict):
            continue
        if "environment" in service:
            service["environment"] = _inject_environment(service["environment"], secrets)

    return yaml.safe_dump(output, sort_keys=False)
