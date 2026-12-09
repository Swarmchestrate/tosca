"""Tests for the sardou library API"""

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from sardou import Sardou
from sardou.sardou import Sardou as SardouInternal
from sardou.validation import TemplateKind
from tests.marks import requires_puccini

CDT_DIR = Path(__file__).parent / "templates" / "cdt"
SAT_DIR = Path(__file__).parent / "templates" / "sat"

_yaml = YAML(typ="safe")


def _load_sardou(filepath, mode):
    """Create a Sardou instance from *filepath* using the given input mode."""
    if mode == "path":
        return Sardou(str(filepath))
    # mode == "dict"
    with open(filepath) as f:
        data = _yaml.load(f)
    return Sardou(content=data)


# ---------------------------------------------------------------------------
# requirements.py — build_expression
# ---------------------------------------------------------------------------


class TestBuildExpression:
    @pytest.fixture
    def build(self):
        from sardou.requirements import build_expression

        return build_expression

    def test_empty_filter_returns_empty_lambda(self, build):
        assert build({}) == "lambda vals: ()"

    def test_no_and_key_returns_empty_lambda(self, build):
        assert build({"$or": []}) == "lambda vals: ()"

    def test_equal_constraint(self, build):
        node_filter = {
            "$and": [
                {
                    "$equal": [
                        {
                            "$get_property": [
                                "SELF",
                                "TARGET",
                                "CAPABILITY",
                                "host",
                                "num-cpus",
                            ]
                        },
                        4,
                    ]
                }
            ]
        }
        result = build(node_filter)
        assert result == "lambda vals: ((vals['host.num-cpus'] == 4))"

    def test_greater_or_equal_constraint(self, build):
        node_filter = {
            "$and": [
                {
                    "$greater_or_equal": [
                        {
                            "$get_property": [
                                "SELF",
                                "TARGET",
                                "CAPABILITY",
                                "host",
                                "mem-size",
                            ]
                        },
                        2,
                    ]
                }
            ]
        }
        result = build(node_filter)
        assert result == "lambda vals: ((vals['host.mem-size'] >= 2))"

    def test_string_value_quoted(self, build):
        node_filter = {
            "$and": [
                {
                    "$equal": [
                        {
                            "$get_property": [
                                "SELF",
                                "TARGET",
                                "CAPABILITY",
                                "locality",
                                "city",
                            ]
                        },
                        "budapest",
                    ]
                }
            ]
        }
        result = build(node_filter)
        assert result == "lambda vals: ((vals['locality.city'] == 'budapest'))"

    def test_multiple_conditions_joined_with_and(self, build):
        node_filter = {
            "$and": [
                {
                    "$greater_or_equal": [
                        {
                            "$get_property": [
                                "SELF",
                                "TARGET",
                                "CAPABILITY",
                                "host",
                                "num-cpus",
                            ]
                        },
                        2,
                    ]
                },
                {
                    "$greater_or_equal": [
                        {
                            "$get_property": [
                                "SELF",
                                "TARGET",
                                "CAPABILITY",
                                "host",
                                "mem-size",
                            ]
                        },
                        4,
                    ]
                },
            ]
        }
        result = build(node_filter)
        assert (
            result
            == "lambda vals: ((vals['host.num-cpus'] >= 2) and (vals['host.mem-size'] >= 4))"
        )

    def test_short_property_path_skipped(self, build):
        node_filter = {
            "$and": [
                {
                    "$equal": [
                        {"$get_property": ["SELF", "TARGET"]},
                        4,
                    ]
                }
            ]
        }
        assert build(node_filter) == "lambda vals: ()"


# ---------------------------------------------------------------------------
# validation.py — validate_reconfiguration
# ---------------------------------------------------------------------------


class TestPostValidate:
    @pytest.fixture
    def validate(self):
        from sardou.validation import validate_reconfiguration

        return validate_reconfiguration

    def _tosca(self, policies, node_templates=None):
        template = {"policies": policies}
        if node_templates is not None:
            template["node_templates"] = node_templates
        return {"service_template": template}

    @staticmethod
    def _kinds(**kinds):
        return {name: {"properties": {"kind": kind}} for name, kind in kinds.items()}

    def test_no_policies_passes(self, validate):
        assert validate({"service_template": {}}) is True

    def test_colocated_with_same_reconfiguration_passes(self, validate):
        tosca = self._tosca(
            [
                {"col": {"type": "swch:Scheduling.Colocation", "targets": ["a", "b"]}},
                {"rec": {"type": "swch:Reconfiguration", "targets": ["a", "b"]}},
            ]
        )
        assert validate(tosca) is True

    def test_partial_reconfiguration_passes(self, validate):
        tosca = self._tosca(
            [
                {"col": {"type": "swch:Scheduling.Colocation", "targets": ["a", "b"]}},
                {"rec1": {"type": "swch:Reconfiguration", "targets": ["a"]}},
            ]
        )
        assert validate(tosca) is True

    def test_colocated_split_across_reconfigurations_raises(self, validate):
        tosca = self._tosca(
            [
                {"col": {"type": "swch:Scheduling.Colocation", "targets": ["a", "b"]}},
                {"rec1": {"type": "swch:Reconfiguration", "targets": ["a"]}},
                {"rec2": {"type": "swch:Reconfiguration", "targets": ["b"]}},
            ]
        )
        with pytest.raises(ValueError, match="Colocated microservices"):
            validate(tosca)

    def test_non_overlapping_groups_pass(self, validate):
        tosca = self._tosca(
            [
                {"col1": {"type": "swch:Scheduling.Colocation", "targets": ["a", "b"]}},
                {"col2": {"type": "swch:Scheduling.Colocation", "targets": ["c", "d"]}},
                {"rec1": {"type": "swch:Reconfiguration", "targets": ["a", "b"]}},
                {"rec2": {"type": "swch:Reconfiguration", "targets": ["c", "d"]}},
            ]
        )
        assert validate(tosca) is True

    def test_partial_overlap_raises(self, validate):
        tosca = self._tosca(
            [
                {
                    "col": {
                        "type": "swch:Scheduling.Colocation",
                        "targets": ["a", "b", "c"],
                    }
                },
                {"rec1": {"type": "swch:Reconfiguration", "targets": ["a", "b"]}},
                {"rec2": {"type": "swch:Reconfiguration", "targets": ["c"]}},
            ]
        )
        with pytest.raises(ValueError, match="Colocated microservices"):
            validate(tosca)

    def test_colocation_without_reconfiguration_passes(self, validate):
        tosca = self._tosca(
            [
                {"col": {"type": "swch:Scheduling.Colocation", "targets": ["a", "b"]}},
            ]
        )
        assert validate(tosca) is True

    def test_reconfiguration_without_colocation_passes(self, validate):
        tosca = self._tosca(
            [
                {"rec1": {"type": "swch:Reconfiguration", "targets": ["a"]}},
                {"rec2": {"type": "swch:Reconfiguration", "targets": ["b"]}},
            ]
        )
        assert validate(tosca) is True

    def test_daemonset_targeted_by_reconfiguration_raises(self, validate):
        tosca = self._tosca(
            [{"rec": {"type": "swch:Reconfiguration", "targets": ["a", "b"]}}],
            self._kinds(a="Deployment", b="DaemonSet"),
        )
        with pytest.raises(ValueError, match=r"cannot be reconfigured: \['b'\]"):
            validate(tosca)

    def test_daemonset_not_targeted_passes(self, validate):
        tosca = self._tosca(
            [{"rec": {"type": "swch:Reconfiguration", "targets": ["a"]}}],
            self._kinds(a="Deployment", b="DaemonSet"),
        )
        assert validate(tosca) is True


# ---------------------------------------------------------------------------
# validation.py — validate_node_names
# ---------------------------------------------------------------------------


class TestValidateNodeNames:
    @pytest.fixture
    def validate(self):
        from sardou.validation import validate_node_names

        return validate_node_names

    def _tosca(self, names):
        return {
            "service_template": {
                "node_templates": {name: {"type": "X"} for name in names}
            }
        }

    def test_no_node_templates_passes(self, validate):
        assert validate({"service_template": {}}) is True

    def test_underscored_names_pass(self, validate):
        assert validate(self._tosca(["swarm", "details_v1"])) is True

    def test_dashed_name_raises(self, validate):
        with pytest.raises(ValueError, match="hyphens are disallowed"):
            validate(self._tosca(["swarm", "noise-sensor1"]))

    def test_error_lists_every_offender(self, validate):
        with pytest.raises(ValueError, match=r"\['audio-class', 'noise-sensor1'\]"):
            validate(self._tosca(["noise-sensor1", "swarm", "audio-class"]))

    def test_post_validate_checks_names_for_a_sat(self):
        from sardou.validation import post_validate

        with pytest.raises(ValueError, match="hyphens are disallowed"):
            post_validate(self._tosca(["noise-sensor1"]), TemplateKind.SAT)

    def test_post_validate_allows_dashes_for_other_kinds(self):
        from sardou.validation import post_validate

        tosca = self._tosca(["m2-medium"])
        assert post_validate(tosca, TemplateKind.CDT) is True
        assert post_validate(tosca) is True


# ---------------------------------------------------------------------------
# validation.py — validate_forecast
# ---------------------------------------------------------------------------


class TestValidateForecast:
    @pytest.fixture
    def validate(self):
        from sardou.validation import validate_forecast

        return validate_forecast

    def _tosca(
        self,
        wanted,
        declared=("node_load",),
        targets=("audio_class",),
        period_evaluation=300,
        reconfigured=("audio_class",),
    ):
        reconfiguration = {
            "type": "swch:Reconfiguration",
            "properties": {"rule": "solve satisfy;"},
            "targets": list(reconfigured),
        }
        if period_evaluation is not None:
            reconfiguration["properties"]["period_evaluation"] = period_evaluation
        return {
            "service_template": {
                "node_templates": {
                    "audio_class": {
                        "capabilities": {
                            "metrics": {
                                "properties": {
                                    "composite": [{"name": name} for name in declared]
                                }
                            }
                        }
                    }
                },
                "policies": [
                    {
                        "load_forecast": {
                            "type": "swch:Forecast",
                            "properties": {"metrics": list(wanted)},
                            "targets": list(targets),
                        }
                    },
                    {"load_reconfiguration": reconfiguration},
                ],
            }
        }

    def test_no_policies_passes(self, validate):
        assert validate({"service_template": {}}) is True

    def test_declared_metric_passes(self, validate):
        assert validate(self._tosca(["node_load"])) is True

    def test_undeclared_metric_raises(self, validate):
        with pytest.raises(ValueError, match=r"do not declare: \['node_temp'\]"):
            validate(self._tosca(["node_load", "node_temp"]))

    def test_raw_metrics_count_as_declared(self, validate):
        tosca = self._tosca(["cpu_idle_instance"], declared=())
        node = tosca["service_template"]["node_templates"]["audio_class"]
        node["capabilities"]["metrics"]["properties"]["raw"] = [
            {"name": "cpu_idle_instance"}
        ]
        assert validate(tosca) is True

    def test_other_policy_types_ignored(self, validate):
        tosca = self._tosca(["node_temp"])
        tosca["service_template"]["policies"][0]["load_forecast"]["type"] = (
            "swch:Reconfiguration"
        )
        assert validate(tosca) is True

    def test_training_settings_with_neural_pipeline_pass(self, validate):
        tosca = self._tosca(["node_load"])
        properties = tosca["service_template"]["policies"][0]["load_forecast"][
            "properties"
        ]
        properties.update({"pipeline": "gmlp", "lr": 0.0005, "epochs": 300})
        assert validate(tosca) is True

    def test_training_settings_with_xgb_raise(self, validate):
        tosca = self._tosca(["node_load"])
        properties = tosca["service_template"]["policies"][0]["load_forecast"][
            "properties"
        ]
        properties.update({"pipeline": "xgb", "epochs": 300})
        with pytest.raises(ValueError, match="'xgb' pipeline does not use"):
            validate(tosca)

    def test_missing_evaluation_period_raises(self, validate):
        with pytest.raises(ValueError, match="no Reconfiguration policy targeting"):
            validate(self._tosca(["node_load"], period_evaluation=None))

    def test_evaluation_period_of_other_targets_does_not_count(self, validate):
        with pytest.raises(ValueError, match="no Reconfiguration policy targeting"):
            validate(self._tosca(["node_load"], reconfigured=("sensor",)))


# ---------------------------------------------------------------------------
# requirements.py — extract_colocation_groups
# ---------------------------------------------------------------------------


class TestExtractColocationGroups:
    @pytest.fixture
    def extract(self):
        from sardou.requirements import extract_colocation_groups

        return extract_colocation_groups

    def test_no_policies_returns_empty(self, extract):
        assert extract({"service_template": {}}) == []

    def test_non_colocation_policy_ignored(self, extract):
        tosca = {
            "service_template": {
                "policies": [
                    {
                        "p1": {
                            "type": "swch:Scheduling.AntiColocation",
                            "targets": ["a", "b"],
                        }
                    }
                ]
            }
        }
        assert extract(tosca) == []

    def test_colocation_targets_extracted(self, extract):
        tosca = {
            "service_template": {
                "policies": [
                    {
                        "p1": {
                            "type": "swch:Scheduling.Colocation",
                            "targets": ["a", "b", "c"],
                        }
                    }
                ]
            }
        }
        result = extract(tosca)
        assert result == [["a", "b", "c"]]

    def test_multiple_colocation_groups(self, extract):
        tosca = {
            "service_template": {
                "policies": [
                    {
                        "p1": {
                            "type": "swch:Scheduling.Colocation",
                            "targets": ["a", "b"],
                        }
                    },
                    {
                        "p2": {
                            "type": "swch:Scheduling.Colocation",
                            "targets": ["c", "d"],
                        }
                    },
                ]
            }
        }
        result = extract(tosca)
        assert len(result) == 2

    def test_empty_dict_returns_empty(self, extract):
        assert extract({}) == []


# ---------------------------------------------------------------------------
# requirements.py — extract_reqs_with_filter
# ---------------------------------------------------------------------------


class TestExtractNodesWithFilter:
    @pytest.fixture
    def extract(self):
        from sardou.requirements import extract_reqs_with_filter

        return extract_reqs_with_filter

    def _tosca(self, node_templates):
        return {"service_template": {"node_templates": node_templates}}

    def test_no_requirements_returns_empty(self, extract):
        tosca = self._tosca({"app": {"type": "swch:Microservice"}})
        assert extract(tosca) == {}

    def test_requirement_without_filter_ignored(self, extract):
        tosca = self._tosca(
            {"app": {"requirements": [{"host": {"node": "some-node"}}]}}
        )
        assert extract(tosca) == {}

    def test_node_with_filter_captured(self, extract):
        nf = {"$and": []}
        tosca = self._tosca({"app": {"requirements": [{"host": {"node_filter": nf}}]}})
        result = extract(tosca)
        assert "app" in result
        assert result["app"]["node_filter"] is nf

    def test_missing_service_template_returns_empty(self, extract):
        assert extract({}) == {}


# ---------------------------------------------------------------------------
# requirements.py — tosca_to_ask_dict
# ---------------------------------------------------------------------------


class TestToscaToAskDict:
    @pytest.fixture
    def to_ask(self):
        from sardou.requirements import tosca_to_ask_dict

        return tosca_to_ask_dict

    def test_no_node_filters_returns_empty(self, to_ask):
        tosca = {"service_template": {"node_templates": {"app": {"type": "X"}}}}
        assert to_ask(tosca) == {}

    def test_output_has_expression_and_colocated(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "worker": {
                        "requirements": [
                            {
                                "host": {
                                    "node_filter": {
                                        "$and": [
                                            {
                                                "$greater_or_equal": [
                                                    {
                                                        "$get_property": [
                                                            "SELF",
                                                            "TARGET",
                                                            "CAPABILITY",
                                                            "host",
                                                            "num-cpus",
                                                        ]
                                                    },
                                                    4,
                                                ]
                                            }
                                        ]
                                    }
                                }
                            }
                        ]
                    }
                }
            }
        }
        result = to_ask(tosca)
        assert "worker" in result
        assert "expression" in result["worker"]
        assert "colocated" in result["worker"]
        assert "vals['host.num-cpus'] >= 4" in result["worker"]["expression"]

    def test_count_taken_from_requirement(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "svc": {
                        "requirements": [
                            {"host": {"count": 3, "node_filter": {"$and": []}}}
                        ]
                    }
                }
            }
        }
        result = to_ask(tosca)
        assert result["svc"]["count"] == 3

    def test_count_defaults_to_one(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "svc": {"requirements": [{"host": {"node_filter": {"$and": []}}}]}
                }
            }
        }
        result = to_ask(tosca)
        assert result["svc"]["count"] == 1

    def test_colocated_empty_when_no_policies(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "svc": {"requirements": [{"host": {"node_filter": {"$and": []}}}]}
                }
            }
        }
        result = to_ask(tosca)
        assert result["svc"]["colocated"] == []

    def test_colocation_groups_representative_only(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "a": {"requirements": [{"host": {"node_filter": {"$and": []}}}]},
                    "b": {"requirements": [{"host": {"node_filter": {"$and": []}}}]},
                },
                "policies": [
                    {
                        "col": {
                            "type": "swch:Scheduling.Colocation",
                            "targets": ["a", "b"],
                        }
                    }
                ],
            }
        }
        result = to_ask(tosca)
        assert "a" in result
        assert "b" not in result
        assert result["a"]["colocated"] == ["b"]

    def test_expression_is_evaluable_lambda(self, to_ask):
        tosca = {
            "service_template": {
                "node_templates": {
                    "svc": {
                        "requirements": [
                            {
                                "host": {
                                    "node_filter": {
                                        "$and": [
                                            {
                                                "$greater_or_equal": [
                                                    {
                                                        "$get_property": [
                                                            "SELF",
                                                            "TARGET",
                                                            "CAPABILITY",
                                                            "host",
                                                            "num-cpus",
                                                        ]
                                                    },
                                                    2,
                                                ]
                                            }
                                        ]
                                    }
                                }
                            }
                        ]
                    }
                }
            }
        }
        result = to_ask(tosca)
        fn = eval(result["svc"]["expression"])
        assert fn({"host.num-cpus": 4}) is True
        assert fn({"host.num-cpus": 1}) is False


# ---------------------------------------------------------------------------
# policies.py — get_affinity
# ---------------------------------------------------------------------------


class TestGetForecast:
    @pytest.fixture
    def get_forecast(self):
        from sardou.policies import get_forecast

        return get_forecast

    def _nodes(self):
        return {
            "audio_class": {
                "capabilities": {
                    "metrics": {
                        "properties": {
                            "raw": [
                                {
                                    "name": "cpu_idle_instance",
                                    "collection_frequency": "30 sec",
                                }
                            ],
                            "composite": [
                                {"name": "node_load", "collection_frequency": "30 sec"},
                                {"name": "node_temp", "collection_frequency": "30 sec"},
                            ],
                        }
                    }
                }
            },
            "sensor": {
                "capabilities": {
                    "metrics": {
                        "properties": {
                            "raw": [
                                {"name": "mem_used", "collection_frequency": "1 min"}
                            ]
                        }
                    }
                }
            },
        }

    @staticmethod
    def _wrap(properties):
        wrapped = {}
        for key, value in properties.items():
            if isinstance(value, list):
                wrapped[key] = {"$list": [{"$primitive": item} for item in value]}
            else:
                wrapped[key] = {"$primitive": value}
        return wrapped

    def _make_sat(
        self, properties, targets=("audio_class",), nodes=None, reconfigurations=None
    ):
        """A SAT with one Forecast policy and the Reconfiguration policies given.

        *reconfigurations* maps a policy name to its period_evaluation, or None
        to leave it unset, and its targets. By default one policy evaluates the
        forecast's targets every 2880 seconds.
        """
        from sardou.sardou import DotDict

        if reconfigurations is None:
            reconfigurations = {"load_reconfiguration": (2880, list(targets))}

        typed = {
            "load_forecast": {
                "types": {"eu.swarmchestrate:0.1::Forecast": {}},
                "properties": self._wrap(properties),
            }
        }
        raw = [{"load_forecast": {"targets": list(targets)}}]
        for name, (period, reconfigured) in reconfigurations.items():
            periods = {} if period is None else {"period_evaluation": period}
            typed[name] = {
                "types": {"eu.swarmchestrate:0.1::Reconfiguration": {}},
                "properties": self._wrap({"rule": "solve satisfy;", **periods}),
            }
            raw.append({name: {"targets": list(reconfigured)}})

        sat = object.__new__(DotDict)
        sat.__dict__["policies"] = DotDict(**typed)
        sat.__dict__["raw"] = DotDict(
            service_template={
                "policies": raw,
                "node_templates": self._nodes() if nodes is None else nodes,
            }
        )
        return sat

    def _result(
        self,
        get_forecast,
        targets=("audio_class",),
        period_evaluation=2880,
        reconfigurations=None,
        **properties,
    ):
        properties.setdefault("metrics", ["node_load", "node_temp"])
        properties.setdefault("resolution", 30)
        if reconfigurations is None:
            reconfigurations = {"load_reconfiguration": (period_evaluation, targets)}
        sat = self._make_sat(properties, targets, reconfigurations=reconfigurations)
        return get_forecast(sat)["load_forecast"]

    def test_no_policies_returns_empty(self, get_forecast):
        from sardou.sardou import DotDict

        assert get_forecast(object.__new__(DotDict)) == {}

    def test_named_metrics_converted_to_settings(self, get_forecast):
        assert self._result(get_forecast) == {
            "targets": ["audio_class"],
            "enabled": True,
            "prediction_target": ["node_load", "node_temp"],
            "STANDARD_METRICS": ["cpu_idle_instance", "node_load", "node_temp"],
            "data_frequency": "30s",
            "poll_interval_seconds": 30.0,
            "horizon": 96,
        }

    def test_disabled_policy_is_passed_through(self, get_forecast):
        result = self._result(get_forecast, enabled=False)
        assert result["enabled"] is False
        assert result["horizon"] == 96

    def test_raw_metric_can_be_predicted(self, get_forecast):
        result = self._result(get_forecast, metrics=["cpu_idle_instance"])
        assert result["prediction_target"] == ["cpu_idle_instance"]

    def test_resolution_coarser_than_collection(self, get_forecast):
        result = self._result(get_forecast, resolution=300)
        assert result["data_frequency"] == "5m"
        assert result["horizon"] == 9
        assert result["poll_interval_seconds"] == 30.0

    def test_optional_periods_converted_when_set(self, get_forecast):
        result = self._result(
            get_forecast,
            lookback_duration=8640,
            history_duration=86400,
            retrain_interval=1800,
            coverage=0.95,
            pipeline="gmlp",
        )
        assert result["window"] == 288
        assert result["parquet_train_size"] == 2880
        assert result["retrain_frequency"] == "30m"
        assert result["conf_q_alpha"] == 0.05
        assert result["pipeline_type"] == "gmlp"

    def test_retrain_interval_lowered_to_supported_cadence(self, get_forecast):
        assert self._result(get_forecast, retrain_interval=1500)[
            "retrain_frequency"
        ] == ("20m")
        assert self._result(get_forecast, retrain_interval=4000)[
            "retrain_frequency"
        ] == ("30m")
        assert self._result(get_forecast, retrain_interval=30)["retrain_frequency"] == (
            "1m"
        )

    def test_steps_are_floored_and_never_zero(self, get_forecast):
        assert self._result(get_forecast, period_evaluation=40)["horizon"] == 1

    def test_horizon_is_the_evaluation_period(self, get_forecast):
        assert self._result(get_forecast, period_evaluation=600)["horizon"] == 20

    def test_longest_evaluation_period_of_the_targets_used(self, get_forecast):
        result = self._result(
            get_forecast,
            targets=("audio_class", "sensor"),
            reconfigurations={
                "audio_reconfiguration": (300, ["audio_class"]),
                "sensor_reconfiguration": (900, ["sensor"]),
                "other_reconfiguration": (3600, ["elsewhere"]),
            },
        )
        assert result["horizon"] == 30

    def test_training_settings_given_to_both_neural_pipelines(self, get_forecast):
        result = self._result(get_forecast, lr=0.0005, epochs=300, patience=50)
        assert {k: v for k, v in result.items() if ".model_params." in k} == {
            "gmlp.model_params.lr": 0.0005,
            "gmlp.model_params.epochs": 300,
            "gmlp.model_params.patience": 50,
            "itransformer.model_params.lr": 0.0005,
            "itransformer.model_params.epochs": 300,
            "itransformer.model_params.patience": 50,
        }

    def test_training_settings_given_to_the_chosen_pipeline(self, get_forecast):
        result = self._result(get_forecast, pipeline="itransformer", epochs=300)
        assert {k: v for k, v in result.items() if ".model_params." in k} == {
            "itransformer.model_params.epochs": 300,
        }

    def test_no_training_settings_unless_set(self, get_forecast):
        assert not any(".model_params." in k for k in self._result(get_forecast))

    def test_training_settings_with_xgb_raise(self, get_forecast):
        with pytest.raises(ValueError, match="'xgb' pipeline does not use"):
            self._result(get_forecast, pipeline="xgb", patience=50)

    def test_no_evaluation_period_raises(self, get_forecast):
        with pytest.raises(ValueError, match="no Reconfiguration policy targeting"):
            self._result(get_forecast, period_evaluation=None)

    def test_no_reconfiguration_of_the_targets_raises(self, get_forecast):
        with pytest.raises(ValueError, match="no Reconfiguration policy targeting"):
            self._result(
                get_forecast,
                reconfigurations={"other_reconfiguration": (300, ["sensor"])},
            )

    def test_undeclared_metric_raises(self, get_forecast):
        with pytest.raises(ValueError, match=r"do not declare: \['node_load'\]"):
            self._result(get_forecast, targets=("sensor",), metrics=["node_load"])

    def test_other_policy_types_ignored(self, get_forecast):
        sat = self._make_sat({"resolution": 30})
        sat.policies.load_forecast["types"] = {
            "eu.swarmchestrate:0.1::Reconfiguration": {}
        }
        assert get_forecast(sat) == {}


# ---------------------------------------------------------------------------
# policies.py — get_affinity
# ---------------------------------------------------------------------------


class TestGetAffinity:
    @pytest.fixture
    def get_affinity(self):
        from sardou.policies import get_affinity

        return get_affinity

    def _make_sat(self, nodes, policies_typed=None, raw_policies=None):
        from sardou.sardou import DotDict

        sat = object.__new__(DotDict)
        sat.__dict__["nodeTemplates"] = DotDict(**nodes)
        if policies_typed is not None:
            sat.__dict__["policies"] = DotDict(**policies_typed)
            sat.__dict__["raw"] = DotDict(
                service_template={"policies": raw_policies or []}
            )
        return sat

    def _anchor(self, result, ms):
        expr = result[ms]["requiredDuringSchedulingIgnoredDuringExecution"][
            "nodeSelectorTerms"
        ][0]["matchExpressions"][0]
        return expr["values"][0]

    def test_no_node_templates_returns_empty(self, get_affinity):
        from sardou.sardou import DotDict

        sat = object.__new__(DotDict)
        assert get_affinity(sat) == {}

    def test_non_microservice_nodes_excluded(self, get_affinity):
        nodes = {"swarm": {"types": {"eu.swarmchestrate::Swarm": {}}}}
        sat = self._make_sat(nodes, {}, [])
        assert get_affinity(sat) == {}

    def test_microservice_gets_own_name_label(self, get_affinity):
        nodes = {"frontend": {"types": {"eu.swarmchestrate::Microservice": {}}}}
        sat = self._make_sat(nodes, {}, [])
        result = get_affinity(sat)
        assert "frontend" in result
        expr = result["frontend"]["requiredDuringSchedulingIgnoredDuringExecution"][
            "nodeSelectorTerms"
        ][0]["matchExpressions"][0]
        assert expr["key"] == "labels.swarmchestrate.eu/ms_id"
        assert expr["operator"] == "In"
        assert expr["values"] == ["frontend"]

    def test_colocation_targets_share_first_target_label(self, get_affinity):
        nodes = {
            "svc_a": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "svc_b": {"types": {"eu.swarmchestrate::Microservice": {}}},
        }
        policies_typed = {
            "col": {
                "types": {"eu.swarmchestrate::Scheduling.Colocation": {}},
                "properties": {},
            }
        }
        raw_policies = [{"col": {"targets": ["svc_a", "svc_b"]}}]
        sat = self._make_sat(nodes, policies_typed, raw_policies)
        result = get_affinity(sat)
        assert self._anchor(result, "svc_a") == "svc_a"
        assert self._anchor(result, "svc_b") == "svc_a"

    def test_single_target_colocation_not_applied(self, get_affinity):
        nodes = {"solo": {"types": {"eu.swarmchestrate::Microservice": {}}}}
        policies_typed = {
            "col": {
                "types": {"eu.swarmchestrate::Scheduling.Colocation": {}},
                "properties": {},
            }
        }
        raw_policies = [{"col": {"targets": ["solo"]}}]
        sat = self._make_sat(nodes, policies_typed, raw_policies)
        result = get_affinity(sat)
        assert self._anchor(result, "solo") == "solo"

    def test_multiple_colocation_groups(self, get_affinity):
        nodes = {
            "a": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "b": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "c": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "d": {"types": {"eu.swarmchestrate::Microservice": {}}},
        }
        policies_typed = {
            "col1": {
                "types": {"eu.swarmchestrate::Scheduling.Colocation": {}},
                "properties": {},
            },
            "col2": {
                "types": {"eu.swarmchestrate::Scheduling.Colocation": {}},
                "properties": {},
            },
        }
        raw_policies = [
            {"col1": {"targets": ["a", "b"]}},
            {"col2": {"targets": ["c", "d"]}},
        ]
        sat = self._make_sat(nodes, policies_typed, raw_policies)
        result = get_affinity(sat)
        assert self._anchor(result, "a") == "a"
        assert self._anchor(result, "b") == "a"
        assert self._anchor(result, "c") == "c"
        assert self._anchor(result, "d") == "c"

    def test_standalone_unaffected_by_colocation(self, get_affinity):
        nodes = {
            "frontend": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "backend": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "standalone": {"types": {"eu.swarmchestrate::Microservice": {}}},
        }
        policies_typed = {
            "col": {
                "types": {"eu.swarmchestrate::Scheduling.Colocation": {}},
                "properties": {},
            }
        }
        raw_policies = [{"col": {"targets": ["frontend", "backend"]}}]
        sat = self._make_sat(nodes, policies_typed, raw_policies)
        result = get_affinity(sat)
        assert self._anchor(result, "frontend") == "frontend"
        assert self._anchor(result, "backend") == "frontend"
        assert self._anchor(result, "standalone") == "standalone"

    def test_non_microservice_nodes_not_in_result(self, get_affinity):
        nodes = {
            "svc": {"types": {"eu.swarmchestrate::Microservice": {}}},
            "swarm": {"types": {"eu.swarmchestrate::Swarm": {}}},
        }
        sat = self._make_sat(nodes, {}, [])
        result = get_affinity(sat)
        assert set(result.keys()) == {"svc"}

    def test_get_affinity_raises_on_non_sat(self):
        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.CDT
        with pytest.raises(TypeError):
            fake.get_affinity()


# ---------------------------------------------------------------------------
# capacities.py — _unwrap
# ---------------------------------------------------------------------------


class TestUnwrap:
    @pytest.fixture
    def unwrap(self):
        from sardou.capacities import _unwrap

        return _unwrap

    def test_primitive_passthrough(self, unwrap):
        assert unwrap(42) == 42
        assert unwrap("hello") == "hello"

    def test_dollar_primitive(self, unwrap):
        assert unwrap({"$primitive": 7}) == 7

    def test_dollar_list(self, unwrap):
        assert unwrap({"$list": [{"$primitive": 1}, {"$primitive": 2}]}) == [1, 2]

    def test_plain_dict_passthrough(self, unwrap):
        assert unwrap({"a": 1, "b": 2}) == {"a": 1, "b": 2}

    def test_plain_dict_with_nested_primitive_not_recursed(self, unwrap):
        # _unwrap only unwraps at the top level; plain dicts are returned as-is
        result = unwrap({"key": {"$primitive": 99}})
        assert result == {"key": {"$primitive": 99}}


# ---------------------------------------------------------------------------
# capacities.py — _is_overall
# ---------------------------------------------------------------------------


class TestIsOverall:
    @pytest.fixture
    def is_overall(self):
        from sardou.capacities import _is_overall

        return _is_overall

    def test_matching_type_returns_true(self, is_overall):
        node = {"types": {"eu.swarmchestrate::OverallCapacity": {}}}
        assert is_overall(node) is True

    def test_non_matching_type_returns_false(self, is_overall):
        node = {"types": {"eu.swarmchestrate::Capacity": {}}}
        assert is_overall(node) is False

    def test_no_types_key_returns_false(self, is_overall):
        assert is_overall({}) is False


# ---------------------------------------------------------------------------
# capacities.py — extract_capacities
# ---------------------------------------------------------------------------


class TestExtractCapacities:
    @pytest.fixture
    def extract(self):
        from sardou.capacities import extract_capacities

        return extract_capacities

    def _node(self, types, caps=None):
        return {"types": types, "capabilities": caps or {}}

    def test_instance_based_returns_capacity_flavour(self, extract):
        nodes = {
            "small": self._node(
                {"eu.swch::Capacity": {}},
                {
                    "capacity": {"properties": {"instances": {"$primitive": 3}}},
                    "host": {"properties": {"num-cpus": {"$primitive": 2}}},
                },
            )
        }
        result = extract(nodes)
        assert "cloud_capacity_flavour" in result
        assert result["cloud_capacity_flavour"]["small"] == 3

    def test_overall_based_returns_capacity_raw(self, extract):
        nodes = {
            "pool": self._node(
                {"eu.swch::OverallCapacity": {}},
                {"capacity": {"properties": {"total": {"$primitive": 100}}}},
            )
        }
        result = extract(nodes)
        assert "cloud_capacity_raw" in result
        assert result["cloud_capacity_raw"]["total"] == 100

    def test_flavour_dict_populated(self, extract):
        nodes = {
            "medium": self._node(
                {"eu.swch::Capacity": {}},
                {"host": {"properties": {"mem-size": {"$primitive": "4"}}}},
            )
        }
        result = extract(nodes)
        assert "medium" in result["cloud_flavours"]
        assert result["cloud_flavours"]["medium"]["host"]["mem-size"] == "4"

    def test_empty_nodes_returns_empty_flavour(self, extract):
        result = extract({})
        assert "cloud_flavours" not in result

    def test_overall_node_excluded_from_flavour(self, extract):
        nodes = {
            "overall": self._node(
                {"eu.swch::OverallCapacity": {}},
                {"capacity": {"properties": {}}},
            )
        }
        result = extract(nodes)
        assert ("cloud_flavours" not in result) or (
            "overall" not in result["cloud_flavours"]
        )


# ---------------------------------------------------------------------------
# capacities.py — extract_cap_id
# ---------------------------------------------------------------------------


class TestExtractCapId:
    @pytest.fixture
    def extract(self):
        from sardou.capacities import extract_cap_id

        return extract_cap_id

    def test_returns_declared_cap_id(self, extract):
        cap_id = "cap-Qm175iT6BmPcpcnLCaSrMYgWPXFu6PPfPwwefj3BBV2LmK-5ccaf339-8680-44f0-8516-946f34549a81"
        assert extract({"name": "cap-aws-uow-us", "cap_id": cap_id}) == cap_id

    def test_missing_cap_id_returns_none(self, extract):
        assert extract({"name": "cap-aws-uow-us"}) is None

    def test_empty_metadata_returns_none(self, extract):
        assert extract({}) is None

    def test_empty_cap_id_returns_none(self, extract):
        assert extract({"cap_id": ""}) is None

    def test_name_is_not_used_as_fallback(self, extract):
        assert extract({"name": "cap-aws-uow-us"}) is None

    def _fake_cdt(self, metadata):
        """A CDT-kind Sardou carrying *metadata* from the resolved template."""
        from sardou.sardou import DotDict

        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.CDT
        if metadata is not None:
            fake.metadata = DotDict(**metadata)
        return fake

    def test_get_cap_id_reads_resolved_metadata(self):
        cap_id = "cap-Qm175iT6BmPcpcnLCaSrMYgWPXFu6PPfPwwefj3BBV2LmK-5ccaf339-8680-44f0-8516-946f34549a81"
        assert self._fake_cdt({"cap_id": cap_id}).get_cap_id() == cap_id

    def test_get_cap_id_without_cap_id_returns_none(self):
        assert self._fake_cdt({"name": "cap-aws-uow-us"}).get_cap_id() is None

    def test_get_cap_id_without_metadata_returns_none(self):
        assert self._fake_cdt(None).get_cap_id() is None


# ---------------------------------------------------------------------------
# monitoring.py — extract_monitoring
# ---------------------------------------------------------------------------


class TestExtractMonitoring:
    @pytest.fixture
    def extract(self):
        from sardou.monitoring import extract_monitoring

        return extract_monitoring

    def test_node_with_metrics_and_slo(self, extract):
        nodes = {
            "app": {
                "capabilities": {
                    "metrics": {
                        "properties": {
                            "raw": [{"name": "cpu_util", "sensor": "Netdata"}],
                            "composite": [
                                {"name": "cpu_avg", "formula": "mean(cpu_util)"}
                            ],
                        }
                    },
                    "slo-constraints": {
                        "properties": {
                            "name": "cpu_slo",
                            "metric": "cpu_avg",
                            "operator": ">",
                            "threshold": 80.0,
                        }
                    },
                }
            }
        }
        result = extract(nodes)
        assert "app" in result
        assert "metrics" in result["app"]
        assert "slo-constraints" in result["app"]
        assert result["app"]["metrics"]["raw"][0]["name"] == "cpu_util"
        assert result["app"]["slo-constraints"]["threshold"] == 80.0

    def test_node_with_metrics_only(self, extract):
        nodes = {
            "svc": {
                "capabilities": {
                    "metrics": {"properties": {"raw": [{"name": "mem_usage"}]}}
                }
            }
        }
        result = extract(nodes)
        assert "svc" in result
        assert result["svc"]["metrics"]["raw"][0]["name"] == "mem_usage"
        assert result["svc"]["slo-constraints"] == {}

    def test_node_with_slo_only(self, extract):
        nodes = {
            "svc": {
                "capabilities": {
                    "slo-constraints": {
                        "properties": {
                            "name": "latency",
                            "operator": "<",
                            "threshold": 100,
                        }
                    }
                }
            }
        }
        result = extract(nodes)
        assert "svc" in result
        assert result["svc"]["slo-constraints"]["threshold"] == 100
        assert result["svc"]["metrics"] == {}

    def test_node_without_capabilities_excluded(self, extract):
        nodes = {"worker": {"properties": {"image": "nginx"}}}
        assert extract(nodes) == {}

    def test_node_with_unrelated_capabilities_excluded(self, extract):
        nodes = {"worker": {"capabilities": {"host": {"properties": {"num-cpus": 4}}}}}
        assert extract(nodes) == {}

    def test_multiple_nodes_mixed(self, extract):
        nodes = {
            "monitored": {
                "capabilities": {"metrics": {"properties": {"raw": [{"name": "cpu"}]}}}
            },
            "plain": {"properties": {"image": "nginx"}},
        }
        result = extract(nodes)
        assert "monitored" in result
        assert "plain" not in result

    def test_empty_nodes_returns_empty(self, extract):
        assert extract({}) == {}

    def test_get_monitoring_raises_on_non_sat(self):
        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.CDT
        with pytest.raises(TypeError):
            fake.get_monitoring()


# ---------------------------------------------------------------------------
# Sardou public API (requires puccini-tosca)
# ---------------------------------------------------------------------------


@requires_puccini
@pytest.mark.parametrize("mode", ["path", "dict"])
class TestSardouCDTAPI:
    """Tests for the Sardou class used as a library, not via CLI."""

    @pytest.fixture
    def cloud_overall(self, mode):
        return _load_sardou(CDT_DIR / "cloud-overall.yaml", mode)

    @pytest.fixture
    def cloud_instances(self, mode):
        return _load_sardou(CDT_DIR / "cloud-instances.yaml", mode)

    def test_sardou_raises_on_missing_file(self, mode):
        if mode == "dict":
            pytest.skip("missing-file check only applies to path mode")
        with pytest.raises(FileNotFoundError):
            Sardou("/tmp/definitely_does_not_exist.yaml")

    def test_sardou_instance_has_path(self, cloud_overall, mode):
        if mode == "path":
            assert cloud_overall.path is not None
        else:
            assert cloud_overall.path is None

    def test_kind_cdt_for_capacity_template(self, cloud_overall, mode):
        assert cloud_overall.kind == TemplateKind.CDT

    def test_get_capacities_returns_dict(self, cloud_overall, mode):
        caps = cloud_overall.get_capacities()
        assert isinstance(caps, dict)
        assert "cloud_flavours" in caps

    def test_get_capacities_raises_on_sat(self, mode):
        """get_capacities() must raise TypeError when called on a SAT."""
        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.SAT
        with pytest.raises(TypeError):
            fake.get_capacities()

    def test_get_cap_id_raises_on_sat(self, mode):
        """get_cap_id() must raise TypeError when called on a SAT."""
        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.SAT
        with pytest.raises(TypeError):
            fake.get_cap_id()

    def test_get_monitoring_raises_on_cdt(self, mode):
        """get_monitoring() must raise TypeError when called on a CDT."""
        fake = object.__new__(SardouInternal)
        fake.kind = TemplateKind.CDT
        with pytest.raises(TypeError):
            fake.get_monitoring()

    def test_get_requirements_returns_dict(self, cloud_overall, mode):
        reqs = cloud_overall.get_requirements()
        assert isinstance(reqs, dict)

    def test_get_cluster_raises_type_error(self, cloud_overall, mode):
        with pytest.raises(TypeError):
            cloud_overall.get_cluster()

    def test_raw_attribute_is_accessible(self, cloud_overall, mode):
        assert hasattr(cloud_overall, "raw")

    def test_cloud_instances_parses(self, cloud_instances, mode):
        assert cloud_instances.kind == TemplateKind.CDT


@requires_puccini
@pytest.mark.parametrize("mode", ["path", "dict"])
class TestSardouSATAPI:
    """Tests for the Sardou class loaded with a SAT (service application template)."""

    @pytest.fixture
    def bookinfo(self, mode):
        return _load_sardou(SAT_DIR / "BookInfo.yaml", mode)

    def test_is_sat_true(self, bookinfo, mode):
        assert bookinfo.kind == TemplateKind.SAT

    def test_get_requirements_returns_dict(self, bookinfo, mode):
        reqs = bookinfo.get_requirements()
        assert isinstance(reqs, dict)

    def test_get_qos_returns_dict(self, bookinfo, mode):
        assert isinstance(bookinfo.get_qos(), dict)

    def test_get_monitoring_returns_dict(self, bookinfo, mode):
        monitoring = bookinfo.get_monitoring()
        assert isinstance(monitoring, dict)

    def test_get_affinity_returns_dict(self, bookinfo, mode):
        assert isinstance(bookinfo.get_affinity(), dict)

    def test_get_capacities_raises_type_error(self, bookinfo, mode):
        with pytest.raises(TypeError):
            bookinfo.get_capacities()

    def test_get_cluster_raises_type_error(self, bookinfo, mode):
        with pytest.raises(TypeError):
            bookinfo.get_cluster()

    def test_raw_attribute_accessible(self, bookinfo, mode):
        assert hasattr(bookinfo, "raw")


# ---------------------------------------------------------------------------
# Integration
# ---------------------------------------------------------------------------


@requires_puccini
@pytest.mark.parametrize("mode", ["path", "dict"])
class TestSATTemplateOutput:
    """Verify that SAT templates produce meaningful, non-empty results."""

    @pytest.fixture
    def bookinfo(self, mode):
        return _load_sardou(SAT_DIR / "BookInfo.yaml", mode)

    def test_bookinfo_requirements_non_empty(self, bookinfo, mode):
        reqs = bookinfo.get_requirements()
        assert reqs, "BookInfo SAT should produce non-empty requirements"

    def test_bookinfo_requirements_have_capabilities(self, bookinfo, mode):
        reqs = bookinfo.get_requirements()
        for node_name, entry in reqs.items():
            assert "expression" in entry, (
                f"Requirement entry '{node_name}' should have expression"
            )
            assert entry["expression"], (
                f"Expression for '{node_name}' should be non-empty"
            )

    def test_bookinfo_requirements_have_metadata(self, bookinfo, mode):
        reqs = bookinfo.get_requirements()
        for node_name, entry in reqs.items():
            assert "colocated" in entry, (
                f"Requirement entry '{node_name}' should have colocated"
            )

    def test_bookinfo_colocation_applied(self, bookinfo):
        reqs = bookinfo.get_requirements()
        # details_v1 and productpage_v1 are colocated; only details_v1 should be representative
        has_colocated = any(len(e["colocated"]) > 0 for e in reqs.values())
        assert has_colocated, "At least one node should have colocated peers"

    def test_bookinfo_expressions_are_evaluable(self, bookinfo):
        reqs = bookinfo.get_requirements()
        for node_name, entry in reqs.items():
            fn = eval(entry["expression"])
            assert callable(fn), (
                f"Expression for '{node_name}' should be a callable lambda"
            )

    def test_bookinfo_affinity_covers_all_microservices(self, bookinfo):
        affinity = bookinfo.get_affinity()
        expected = {
            "details_v1",
            "ratings_v1",
            "reviews_v1",
            "reviews_v2",
            "reviews_v3",
            "productpage_v1",
        }
        assert set(affinity.keys()) == expected

    def test_bookinfo_frontend_colocation_uses_first_target(self, bookinfo):
        affinity = bookinfo.get_affinity()

        def anchor(ms):
            return affinity[ms]["requiredDuringSchedulingIgnoredDuringExecution"][
                "nodeSelectorTerms"
            ][0]["matchExpressions"][0]["values"][0]

        # details_v1 is the first target of frontend_colocation
        assert anchor("details_v1") == "details_v1"
        assert anchor("productpage_v1") == "details_v1"

    def test_bookinfo_reviews_colocation_uses_first_target(self, bookinfo):
        affinity = bookinfo.get_affinity()

        def anchor(ms):
            return affinity[ms]["requiredDuringSchedulingIgnoredDuringExecution"][
                "nodeSelectorTerms"
            ][0]["matchExpressions"][0]["values"][0]

        # reviews_v1 is the first target of reviews_colocation
        assert anchor("reviews_v1") == "reviews_v1"
        assert anchor("reviews_v2") == "reviews_v1"
        assert anchor("reviews_v3") == "reviews_v1"

    def test_bookinfo_standalone_microservice_uses_own_label(self, bookinfo):
        affinity = bookinfo.get_affinity()
        value = affinity["ratings_v1"][
            "requiredDuringSchedulingIgnoredDuringExecution"
        ]["nodeSelectorTerms"][0]["matchExpressions"][0]["values"][0]
        assert value == "ratings_v1"


@requires_puccini
@pytest.mark.parametrize("mode", ["path", "dict"])
class TestCDTTemplateOutput:
    """Verify that CDT templates produce meaningful, non-empty capacities."""

    @pytest.fixture(params=["cloud-overall.yaml", "cloud-instances.yaml"])
    def cdt(self, request, mode):
        return _load_sardou(CDT_DIR / request.param, mode)

    @pytest.fixture()
    def edge_cdt(self, mode):
        return _load_sardou(CDT_DIR / "edge.yaml", mode)

    def test_capacities_non_empty(self, cdt, mode):
        caps = cdt.get_capacities()
        assert caps, "CDT should produce non-empty capacities"

    def test_capacities_have_cloud_flavours(self, cdt, mode):
        caps = cdt.get_capacities()
        assert "cloud_flavours" in caps
        assert caps["cloud_flavours"], "CDT cloud_flavours dict should be non-empty"

    def test_edge_capacities_have_edge_instances(self, edge_cdt, mode):
        caps = edge_cdt.get_capacities()
        assert "edge_instances" in caps
        assert caps["edge_instances"], "CDT edge_instances dict should be non-empty"

    def test_flavour_entries_have_properties(self, cdt, mode):
        caps = cdt.get_capacities()
        for flavour_name, flavour in caps["cloud_flavours"].items():
            assert flavour, (
                f"Flavour '{flavour_name}' should have at least one capability"
            )

    def test_edge_flavour_entries_have_properties(self, edge_cdt, mode):
        caps = edge_cdt.get_capacities()
        for flavour_name, edge in caps["edge_instances"].items():
            assert edge, f"Edge '{flavour_name}' should have at least one capability"

    def test_cloud_flavour_capacity(self, cdt, mode):
        caps = cdt.get_capacities()
        assert caps.get("cloud_capacity_flavour") or caps.get("cloud_capacity_raw"), (
            "Cloud CDT should have a cloud_capacity_"
        )

    def test_edge_flavour_capacity_is_empty(self, edge_cdt, mode):
        caps = edge_cdt.get_capacities()
        assert not caps.get("cloud_capacity_flavour"), (
            "Edge CDT should not have cloud_capacity_flavour"
        )


OFFER_DIR = Path(__file__).parent / "templates" / "offer"

_rdt_scenarios = [
    ("cloud-instances", "cloud-instances.yaml", "offer-cloud.yaml"),
    ("cloud-overall", "cloud-overall.yaml", "offer-cloud.yaml"),
    ("edge", "edge.yaml", "offer-edge.yaml"),
]


@requires_puccini
@pytest.mark.parametrize(
    "cdt_file, offer_file",
    [(c, o) for _, c, o in _rdt_scenarios],
    ids=[name for name, _, _ in _rdt_scenarios],
)
class TestSardouRDTAPI:
    """Tests for RDT generation from a CDT and a selected offer."""

    @pytest.fixture
    def cdt(self, cdt_file):
        return Sardou(str(CDT_DIR / cdt_file))

    @pytest.fixture
    def offer(self, offer_file):
        with open(OFFER_DIR / offer_file) as f:
            return _yaml.load(f)

    @pytest.fixture
    def rdt(self, cdt, offer, tmp_path):
        out = str(tmp_path / "rdt.yaml")
        cdt.generate_rdt(offer, out)
        return Sardou(out)

    def test_rdt_has_one_node_per_offer_entry(self, rdt, offer):
        nodes = rdt.nodeTemplates._to_dict()
        assert set(nodes.keys()) == set(_get_offer_keys(offer))

    def test_rdt_nodes_keyed_by_offer_key(self, rdt, offer):
        nodes = rdt.nodeTemplates._to_dict()
        for key in _get_offer_keys(offer):
            assert key in nodes

    def test_rdt_node_has_count(self, rdt):
        nodes = rdt.nodeTemplates._to_dict()
        for node in nodes.values():
            assert "count" in node

    def test_duplicate_res_id_produces_separate_nodes(self, rdt, offer):
        """Nodes with same res_id but different keys should be separate."""
        nodes = rdt.nodeTemplates._to_dict()
        keys = _get_offer_keys(offer)
        for key in keys:
            assert key in nodes

    def test_rdt_node_inherits_cdt_type(self, cdt, rdt, offer):
        cdt_nodes = cdt.nodeTemplates._to_dict()
        rdt_nodes = rdt.nodeTemplates._to_dict()
        for key in _get_offer_keys(offer):
            res_id = _get_offer_res_id(offer, key)
            cdt_types = set(cdt_nodes[res_id]["types"])
            rdt_types = set(rdt_nodes[key]["types"])
            assert cdt_types.issubset(rdt_types)

    def test_rdt_metadata_has_kind(self, rdt):
        assert rdt.metadata._to_dict().get("kind") == "RDT"

    def test_invalid_res_id_raises(self, cdt, offer_file):
        # Simulate new-offer.json structure with invalid res_id
        bad_offer = {
            "details_v1": {
                "bad-resource": {"ids": {"res_id": "nonexistent"}, "count": 1}
            }
        }
        with pytest.raises(KeyError):
            cdt.generate_rdt(bad_offer, "/dev/null")

    def test_offer_properties_merged_into_node(self, cdt, offer_file, tmp_path):
        """Properties from offer are added to the RDT node."""
        res_id = next(iter(cdt.nodeTemplates._to_dict()))
        offer = {
            "ms1": {
                "offer-key": {
                    "ids": {"res_id": res_id},
                    "count": 1,
                    "properties": {
                        "ingress-rules": [{"from": 80, "to": 80, "protocol": "TCP"}]
                    },
                }
            }
        }
        out = str(tmp_path / "rdt.yaml")
        cdt.generate_rdt(offer, out)
        rdt = Sardou(out)
        props = rdt.nodeTemplates._to_dict()["offer-key"]["properties"]
        assert "ingress-rules" in props

    def test_offer_properties_do_not_overwrite_cdt_properties(
        self, cdt, offer_file, tmp_path
    ):
        """Existing CDT node properties are not overwritten by offer properties."""
        cdt_nodes = cdt.nodeTemplates._to_dict()
        res_id = next(k for k, v in cdt_nodes.items() if v.get("properties"))
        existing_prop = next(iter(cdt_nodes[res_id]["properties"]))
        offer = {
            "ms1": {
                "offer-key": {
                    "ids": {"res_id": res_id},
                    "count": 1,
                    "properties": {existing_prop: "OVERWRITTEN"},
                }
            }
        }
        out = str(tmp_path / "rdt.yaml")
        cdt.generate_rdt(offer, out)
        rdt = Sardou(out)
        props = rdt.nodeTemplates._to_dict()["offer-key"]["properties"]
        assert props[existing_prop] != "OVERWRITTEN"


# Helper functions for offer key extraction
def _get_offer_keys(offer):
    if isinstance(offer, list):
        offer = offer[0]
    if all(isinstance(v, dict) and "res_id" in v for v in offer.values()):
        return list(offer.keys())
    keys = []
    for ms_data in offer.values():
        if isinstance(ms_data, dict):
            for offer_key, offer_data in ms_data.items():
                if isinstance(offer_data, dict) and "ids" in offer_data:
                    keys.append(offer_key)
    return keys


def _get_offer_res_id(offer, key):
    if isinstance(offer, list):
        offer = offer[0]
    if key in offer and "res_id" in offer[key]:
        return offer[key]["res_id"]
    for ms_data in offer.values():
        if isinstance(ms_data, dict) and "ids" in ms_data.get(key, {}):
            return ms_data[key]["ids"].get("res_id")
    return None
