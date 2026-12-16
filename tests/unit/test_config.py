"""Config loading: defaults < YAML file < environment variables."""

import dataclasses
from pathlib import Path

import pytest

from deepsearch.core.config import (
    ConfigError,
    ModelSettings,
    Settings,
    half_the_cores,
    load_settings,
)
from deepsearch.models.registry import MODELS, ModelError

REPO_ROOT = Path(__file__).parents[2]
NO_ENV: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _empty_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test in an empty folder so a developer's real ./config.yaml can't leak in."""
    monkeypatch.chdir(tmp_path)


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_when_no_file_and_no_env() -> None:
    assert load_settings(environ=NO_ENV) == Settings()


def test_example_config_matches_defaults() -> None:
    """config.yaml.example documents the defaults; keep the two in sync."""
    assert load_settings(REPO_ROOT / "config.yaml.example", environ=NO_ENV) == Settings()


def test_file_overrides_only_what_it_sets(tmp_path: Path) -> None:
    path = write_config(tmp_path, "models:\n  device: cpu\n")

    settings = load_settings(path, environ=NO_ENV)

    assert settings.models.device == "cpu"
    assert settings.models.embedder == Settings().models.embedder
    assert settings.storage == Settings().storage


def test_env_overrides_file(tmp_path: Path) -> None:
    path = write_config(tmp_path, "models:\n  device: cpu\n")

    settings = load_settings(path, environ={"DEEPSEARCH_MODELS__DEVICE": "cuda"})

    assert settings.models.device == "cuda"


def test_env_value_is_parsed_as_yaml_list() -> None:
    settings = load_settings(None, environ={"DEEPSEARCH_INDEX__ROOTS": "[docs, notes]"})

    assert settings.index.roots == [Path("docs"), Path("notes")]


def test_config_file_from_env_var(tmp_path: Path) -> None:
    path = write_config(tmp_path, "storage:\n  db_path: elsewhere.db\n")

    settings = load_settings(environ={"DEEPSEARCH_CONFIG": str(path)})

    assert settings.storage.db_path == tmp_path / "elsewhere.db"  # from the file's folder


def test_hebrew_and_windows_paths_survive(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        "index:\n  roots:\n    - C:\\Users\\דני\\מסמכים\n    - ~/סיכומים/שנה א'\n",
    )

    roots = load_settings(path, environ=NO_ENV).index.roots

    assert [str(p) for p in roots] == [
        str(Path("C:\\Users\\דני\\מסמכים")),
        str(Path("~/סיכומים/שנה א'")),
    ]


def test_windows_path_in_env_var_is_kept_verbatim() -> None:
    settings = load_settings(None, environ={"DEEPSEARCH_STORAGE__DB_PATH": r"C:\data\ds.db"})

    assert settings.storage.db_path == Path(r"C:\data\ds.db")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("models:\n  device: gpu\n", "device"),  # not an allowed value
        ("models:\n  devcie: cpu\n", "devcie"),  # typo -> unknown key
        ("modles:\n  device: cpu\n", "modles"),  # unknown section
        ("models: [unclosed\n", "not valid YAML"),
        ("- just\n- a list\n", "mapping at the top level"),
        ("chunking:\n  max_tokens: 100\n  overlap_tokens: 60\n", "at most half"),
        ("chunking:\n  max_tokens: 8\n", "max_tokens"),  # below the minimum of 32
        ("vector_index:\n  connectivity: 2\n", "connectivity"),  # below the minimum of 4
        ("vector_index:\n  expansion_search: 0\n", "expansion_search"),
        ("vector_index:\n  save_every_minutes: 0\n", "save_every_minutes"),
        ("models:\n  backend: tensorflow\n", "backend"),
        ("models:\n  onnx_file: onnx/model.bin\n", "onnx_file"),  # not an .onnx file
        ("models:\n  onnx_file: ../../secret.onnx\n", "onnx_file"),  # outside the repository
        ("models:\n  onnx_file: /model.onnx\n", "onnx_file"),
        ("models:\n  threads: 0\n", "threads"),
    ],
)
def test_invalid_file_raises_clear_error(tmp_path: Path, text: str, message: str) -> None:
    path = write_config(tmp_path, text)

    with pytest.raises(ConfigError, match=message):
        load_settings(path, environ=NO_ENV)


def test_missing_explicit_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "nope.yaml", environ=NO_ENV)


@pytest.mark.parametrize(
    "name", ["DEEPSEARCH_DEVICE", "DEEPSEARCH_MODELS__", "DEEPSEARCH___DEVICE"]
)
def test_malformed_env_name_raises(name: str) -> None:
    with pytest.raises(ConfigError, match="expected DEEPSEARCH_<SECTION>__<KEY>"):
        load_settings(None, environ={name: "cpu"})


def test_settings_are_immutable() -> None:
    settings = Settings()

    with pytest.raises(ValueError, match="frozen"):
        settings.models.device = "cpu"  # type: ignore[misc]


def test_empty_file_means_defaults(tmp_path: Path) -> None:
    path = write_config(tmp_path, "# only a comment\n")

    assert load_settings(path, environ=NO_ENV) == Settings()


def test_env_cannot_treat_a_value_as_a_section() -> None:
    with pytest.raises(ConfigError, match="'device' is a value, not a section"):
        load_settings(
            None,
            environ={"DEEPSEARCH_MODELS__DEVICE": "cpu", "DEEPSEARCH_MODELS__DEVICE__X": "1"},
        )


def test_env_value_that_is_not_yaml_is_kept_as_string() -> None:
    settings = load_settings(None, environ={"DEEPSEARCH_MODELS__EMBEDDER": "[unclosed"})

    assert settings.models.embedder == "[unclosed"


def test_the_engine_names_what_runs_the_model() -> None:
    # The default: ONNX Runtime with the model's own choice of file (ADR-005 amendment).
    assert Settings().models.backend == "onnx"
    assert Settings().models.engine == "onnx onnx/model_int8.onnx"
    e5 = load_settings(
        None, environ={"DEEPSEARCH_MODELS__EMBEDDER": "intfloat/multilingual-e5-small"}
    )
    assert e5.models.engine == "onnx onnx/model.onnx"
    chosen = load_settings(None, environ={"DEEPSEARCH_MODELS__ONNX_FILE": "onnx/model_fp16.onnx"})
    assert chosen.models.engine == "onnx onnx/model_fp16.onnx"
    torch = load_settings(None, environ={"DEEPSEARCH_MODELS__BACKEND": "torch"})
    assert torch.models.engine == "torch"


def test_a_model_without_an_onnx_file_needs_the_torch_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    e5 = MODELS["intfloat/multilingual-e5-small"]
    monkeypatch.setitem(
        MODELS, "test/no-onnx", dataclasses.replace(e5, name="test/no-onnx", onnx_file=None)
    )
    models = ModelSettings(embedder="test/no-onnx")

    with pytest.raises(ModelError, match=r"no ONNX file: set models\.backend to torch"):
        _ = models.engine
    assert ModelSettings(embedder="test/no-onnx", backend="torch").engine == "torch"


def test_long_files_get_vectors_for_their_first_200_chunks_by_default() -> None:
    assert Settings().chunking.max_chunks_per_file == 200
    unlimited = load_settings(None, environ={"DEEPSEARCH_CHUNKING__MAX_CHUNKS_PER_FILE": "null"})
    assert unlimited.chunking.max_chunks_per_file is None
    with pytest.raises(ConfigError, match="max_chunks_per_file"):
        load_settings(None, environ={"DEEPSEARCH_CHUNKING__MAX_CHUNKS_PER_FILE": "0"})


@pytest.mark.parametrize(("cores", "threads"), [(16, 8), (10, 5), (3, 1), (1, 1)])
def test_half_the_cores_is_at_least_one(cores: int, threads: int) -> None:
    assert half_the_cores(cores) == threads


def test_the_model_uses_half_the_cores_unless_threads_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Search and the indexing worker each run a model while the app indexes: half each fits
    the cores (measured 2026-12-16, ADR-023)."""
    monkeypatch.setattr("deepsearch.core.config.os.cpu_count", lambda: 16)

    assert ModelSettings().cpu_threads == 8
    assert ModelSettings(threads=3).cpu_threads == 3
