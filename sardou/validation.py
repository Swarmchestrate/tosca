import copy
import logging
import subprocess
from enum import Enum
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .cache import resolve_imports

logger = logging.getLogger(__name__)


COLOCATION_SUFFIX = "Scheduling.Colocation"
RECONFIGURATION_SUFFIX = "Reconfiguration"
FORECAST_SUFFIX = "Forecast"
METRIC_GROUPS = ("raw", "composite")
# Forecast settings that only the neural pipelines train with.
TRAINING_SETTINGS = ("lr", "epochs", "patience")
NEURAL_PIPELINES = ("gmlp", "itransformer")


class TemplateKind(Enum):
    SAT = "sat"
    CDT = "cdt"
    RDT = "rdt"
    TDT = "tdt"


def requires_kind(kind):
    def decorator(fn):
        @wraps(fn)
        def wrapper(self, *args, **kwargs):
            if self.kind != kind:
                raise TypeError(f"{fn.__name__}() requires a {kind.value.upper()}")
            return fn(self, *args, **kwargs)

        return wrapper

    return decorator


PUCCINI_CMD = "/usr/bin/puccini-tosca"
PUCCINI_FLAGS = ["-x", "data_types.string.permissive"]

# Read and update YAML using ruamel.yaml
yaml = YAML()
yaml.width = 4096


def _strip_blank_lines(text):
    """Strip whitespace from otherwise blank lines so ruamel preserves them."""
    return "\n".join("" if line.isspace() else line for line in text.split("\n"))


def prevalidate(input_data):
    if isinstance(input_data, Path):
        if not input_data.exists():
            logger.error(f"File does not exist: {input_data}")
            return False
        try:
            text = input_data.read_text()
            data = yaml.load(_strip_blank_lines(text))
        except (OSError, YAMLError) as e:
            logger.error(f"Error reading YAML file {input_data}: {e}")
            return False
    elif isinstance(input_data, dict):
        # Work on a copy — prevalidate rewrites imports/urls in place, and a
        # caller reusing the same dict must keep its original http(s) imports
        # so they get revalidated on each call.
        data = copy.deepcopy(input_data)
    else:
        try:
            if isinstance(input_data, str):
                input_data = _strip_blank_lines(input_data)
            data = yaml.load(input_data)
        except YAMLError as e:
            logger.error(f"Error parsing YAML content: {e}")
            return False

    if not data:
        logger.error("No YAML content found")
        return False

    imports = data.get("imports", [])
    template = data.get("service_template", {})

    for imp in imports:
        if isinstance(imp, dict) and "profile" in imp:
            imp["url"] = imp.pop("profile")

    resolve_imports(data)

    for node in template.get("node_templates", {}).values():
        node.pop("node_filter", None)

    return data


def classify_template(template) -> TemplateKind:
    """Classify a parsed template as SAT, CDT, RDT, or TDT."""

    kind_str = template._to_dict()["metadata"].get("kind", "").lower()
    try:
        return TemplateKind(kind_str)
    except ValueError:
        pass

    nodes = template.nodeTemplates._to_dict()
    if not nodes:
        return TemplateKind.TDT

    has_capacity = any(
        any(k.endswith("::Capacity") for k in node.get("types", {}))
        for node in nodes.values()
    )
    has_microservice = any(
        any(k.endswith("::Microservice") for k in node.get("types", {}))
        for node in nodes.values()
    )

    if has_capacity and has_microservice:
        raise ValueError(
            "Invalid template: cannot have both Capacity and Microservice definitions"
        )

    if has_capacity:
        return TemplateKind.CDT

    return TemplateKind.SAT


def post_validate(tosca_dict, kind=None) -> bool:
    """Perform any post validation steps."""
    if kind == TemplateKind.SAT:
        validate_node_names(tosca_dict)
        validate_forecast(tosca_dict)

    return validate_reconfiguration(tosca_dict)


def validate_forecast(tosca_dict) -> bool:
    """Validate that a Forecast policy can be configured from the template.

    A metric can only be predicted where it is collected, so every metric a
    Forecast policy names appears in the monitoring declarations of at least
    one microservice the policy targets. Predictions reach as far ahead as the
    next evaluation of the reconfiguration rule they inform, so a Reconfiguration
    policy targeting the same microservices sets period_evaluation. Training
    settings are only given to a pipeline that uses them.
    """
    template = tosca_dict.get("service_template", {})
    node_templates = template.get("node_templates", {})
    policies = template.get("policies", [])

    # The microservices of each Reconfiguration policy that sets the period.
    evaluated = [
        set(data.get("targets", []) or [])
        for policy in policies
        for data in policy.values()
        if str(data.get("type", "")).endswith(RECONFIGURATION_SUFFIX)
        and (data.get("properties", {}) or {}).get("period_evaluation") is not None
    ]

    for policy in policies:
        for name, data in policy.items():
            if not str(data.get("type", "")).endswith(FORECAST_SUFFIX):
                continue

            targets = data.get("targets", []) or []
            declared = set()
            for target in targets:
                capabilities = node_templates.get(target, {}).get("capabilities", {})
                metrics = capabilities.get("metrics", {}).get("properties", {}) or {}
                for group in METRIC_GROUPS:
                    declared.update(
                        metric.get("name")
                        for metric in metrics.get(group) or []
                        if metric.get("name")
                    )

            properties = data.get("properties", {}) or {}
            wanted = properties.get("metrics", []) or []
            missing = sorted(set(wanted) - declared)
            if missing:
                raise ValueError(
                    f"Forecast policy '{name}' names metrics that its targets "
                    f"{sorted(targets)} do not declare: {missing}"
                )

            pipeline = properties.get("pipeline")
            set_here = [key for key in TRAINING_SETTINGS if key in properties]
            if set_here and pipeline is not None and pipeline not in NEURAL_PIPELINES:
                raise ValueError(
                    f"Forecast policy '{name}' sets {set_here}, which the "
                    f"'{pipeline}' pipeline does not use"
                )

            if not any(set(targets) & reconfigured for reconfigured in evaluated):
                raise ValueError(
                    f"Forecast policy '{name}' takes its horizon from "
                    f"period_evaluation, but no Reconfiguration policy targeting "
                    f"{sorted(targets)} sets one"
                )

    return True


def validate_node_names(tosca_dict) -> bool:
    """Validate that no node template name contains a hyphen.

    Only applies to SATs - capacities name their nodes after provider
    flavours, which conventionally carry hyphens.
    """
    node_templates = tosca_dict.get("service_template", {}).get("node_templates", {})

    offenders = sorted(name for name in node_templates if "-" in name)
    if offenders:
        raise ValueError(
            f"As of Sardou v0.14.0, hyphens are disallowed in node template "
            f"names: {offenders}. Use underscores instead."
        )

    return True


def validate_reconfiguration(tosca_dict) -> bool:
    """Validate that colocated microservices are not split across
    different Reconfiguration policies, and that no Reconfiguration
    policy targets a DaemonSet."""
    template = tosca_dict.get("service_template", {})
    policies = template.get("policies", [])

    colocation_groups = []
    reconfig_targets = {}

    for policy in policies:
        for name, data in policy.items():
            ptype = data.get("type", "")
            targets = data.get("targets", [])
            if ptype.endswith(COLOCATION_SUFFIX):
                colocation_groups.append(set(targets))
            elif ptype.endswith(RECONFIGURATION_SUFFIX):
                reconfig_targets[name] = set(targets)

    for group in colocation_groups:
        matching_policies = [
            name for name, targets in reconfig_targets.items() if targets & group
        ]
        if len(matching_policies) > 1:
            raise ValueError(
                f"Colocated microservices {sorted(group)} are targeted by "
                f"different Reconfiguration policies: {matching_policies}"
            )

    # A DaemonSet runs one pod on each of its nodes, so it cannot be scaled
    # or moved.
    daemonsets = {
        name
        for name, node in (template.get("node_templates") or {}).items()
        if ((node or {}).get("properties") or {}).get("kind") == "DaemonSet"
    }
    for name, targets in reconfig_targets.items():
        targeted = sorted(targets & daemonsets)
        if targeted:
            raise ValueError(
                f"Reconfiguration policy '{name}' targets DaemonSet "
                f"microservices, which cannot be reconfigured: {targeted}"
            )

    return True


def validate_template(input_data) -> bool:
    # will run the puccini-tosca parse <with flag>
    yaml_data = prevalidate(input_data)

    if isinstance(input_data, Path):
        file_label = str(input_data)
    elif isinstance(input_data, dict):
        file_label = "(dict content)"
    else:
        file_label = "(string content)"

    # open a temp file
    with NamedTemporaryFile() as temp_file:
        yaml.dump(yaml_data, temp_file)

        try:
            result = subprocess.run(
                [PUCCINI_CMD, "parse", str(temp_file.name)] + PUCCINI_FLAGS,
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                logger.info(f"Processed successfully: {file_label}")
                return result
            else:
                logger.error(f"Failed to process: {file_label}")
                logger.error(result.stderr.strip() or result.stdout.strip())
                return None

        except FileNotFoundError:
            raise FileNotFoundError(
                f"Puccini not found at {PUCCINI_CMD}. Please install it first."
            )
