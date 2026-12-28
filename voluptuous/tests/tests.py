# fmt: off
import collections
import contextvars
import copy
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import typing
import zipfile
from enum import Enum
from pathlib import Path

import pytest

import voluptuous._i18n as _i18n
from voluptuous import (
    ALLOW_EXTRA,
    PREVENT_EXTRA,
    REMOVE_EXTRA,
    All,
    AllInvalid,
    Any,
    Clamp,
    Coerce,
    Contains,
    ContainsInvalid,
    DataclassSchema,
    Date,
    Datetime,
    Email,
    EmailInvalid,
    Equal,
    ExactSequence,
    Exclusive,
    Extra,
    FqdnUrl,
    In,
    Inclusive,
    InInvalid,
    Invalid,
    IsDir,
    IsFile,
    IsTrue,
    Length,
    Literal,
    LiteralInvalid,
    Marker,
    Match,
    MatchInvalid,
    Maybe,
    MultipleInvalid,
    NotIn,
    NotInInvalid,
    Number,
    Object,
    Optional,
    PathExists,
    Range,
    Remove,
    Replace,
    Required,
    Schema,
    SchemaError,
    Self,
    SomeOf,
    TooManyValid,
    TypeInvalid,
    Union,
    Unordered,
    Url,
    UrlInvalid,
    create_dataclass_schema,
    raises,
    validate,
)
from voluptuous.humanize import humanize_error
from voluptuous.util import Capitalize, Lower, Strip, Title, Upper

# fmt: on

I18N_LOCALE_DIR = Path(__file__).resolve().parent / "fixtures" / "locale"
I18N_REQUIRED_DE = "erforderliches feld fehlt"


def _reset_i18n_translator():
    _i18n._translator.set(None)
    _i18n._default_translator = _i18n._identity


@pytest.fixture(autouse=True)
def _restore_i18n_translator():
    _reset_i18n_translator()
    yield
    _reset_i18n_translator()


def test_new_required_test():
    schema = Schema(
        {
            'my_key': All(int, Range(1, 20)),
        },
        required=True,
    )
    assert schema.required


def test_i18n_set_gettext():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    try:
        assert _i18n.gettext("value") == "localized:value"
        assert _i18n._translator.get() is None
    finally:
        _reset_i18n_translator()


def test_configure_i18n_fallback_keeps_identity(tmp_path):
    translated = _i18n.configure_i18n(
        localedir=str(tmp_path),
        languages=("xx",),
    )
    assert translated("message") == "message"
    assert _i18n.gettext("value") == "value"

    _reset_i18n_translator()


def test_unconfigured_i18n_ignores_process_gettext(monkeypatch):
    previous_domain = _i18n._gettext.textdomain()
    previous_localedir = _i18n._gettext.bindtextdomain("voluptuous")

    try:
        monkeypatch.setenv("LANGUAGE", "de")
        _i18n._gettext.bindtextdomain("voluptuous", str(I18N_LOCALE_DIR))
        _i18n._gettext.textdomain("voluptuous")

        assert _i18n._gettext.gettext("required key not provided") == I18N_REQUIRED_DE
        assert _i18n.gettext("required key not provided") == (
            "required key not provided"
        )
    finally:
        _i18n._gettext.textdomain(previous_domain)
        _i18n._gettext.bindtextdomain("voluptuous", previous_localedir)


def test_configure_i18n_without_localedir_does_not_probe_package_locale(monkeypatch):
    call = {}

    class FakeTranslations:
        def gettext(self, message: str) -> str:
            return f"localized({message})"

    def fake_translation(
        domain: str,
        localedir: typing.Optional[str] = None,
        languages: typing.Optional[list[str]] = None,
        fallback: bool = True,
    ) -> object:
        call.update(
            domain=domain,
            localedir=localedir,
            languages=languages,
            fallback=fallback,
        )
        return FakeTranslations()

    if hasattr(_i18n, "_resolve_localedir"):
        monkeypatch.setattr(
            _i18n,
            "_resolve_localedir",
            lambda localedir=None: "/unexpected/package/locale",
        )
    monkeypatch.setattr(_i18n._gettext, "translation", fake_translation)

    translated = _i18n.configure_i18n(languages="de")

    assert translated("hello") == "localized(hello)"
    assert call["domain"] == "voluptuous"
    assert call["localedir"] is None
    assert call["languages"] == ["de"]
    assert call["fallback"] is True


def test_configure_i18n_passes_parameters(monkeypatch, tmp_path):
    call = {}

    class FakeTranslations:
        def gettext(self, message: str) -> str:
            return f"localized({message})"

    def fake_translation(
        domain: str,
        localedir: typing.Optional[str] = None,
        languages: typing.Optional[list[str]] = None,
        fallback: bool = True,
    ) -> object:
        call.update(
            domain=domain,
            localedir=localedir,
            languages=languages,
            fallback=fallback,
        )
        return FakeTranslations()

    monkeypatch.setattr(_i18n._gettext, "translation", fake_translation)

    translated = _i18n.configure_i18n(
        domain="voluptuous-test",
        localedir=str(tmp_path),
        languages=("de",),
        fallback=False,
    )

    assert translated("hello") == "localized(hello)"
    assert _i18n.gettext("value") == "localized(value)"
    assert call["domain"] == "voluptuous-test"
    assert call["localedir"] == str(tmp_path)
    assert call["languages"] == ["de"]
    assert call["fallback"] is False

    _reset_i18n_translator()


def test_gettext_scope_temporary_override():
    _reset_i18n_translator()

    with _i18n.gettext_scope(lambda message: f"scoped:{message}"):
        assert _i18n.gettext("value") == "scoped:value"

    assert _i18n.gettext("value") == "value"


def test_gettext_scope_supports_nesting():
    _reset_i18n_translator()

    with _i18n.gettext_scope(lambda message: f"outer:{message}"):
        with _i18n.gettext_scope(lambda message: f"inner:{message}"):
            assert _i18n.gettext("value") == "inner:value"
        assert _i18n.gettext("value") == "outer:value"


def test_message_decorator_uses_runtime_localizer():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    try:
        with pytest.raises(
            MultipleInvalid,
            match="localized:value was not true",
        ):
            Schema(IsTrue())(False)
    finally:
        _reset_i18n_translator()


def test_message_decorator_respects_explicit_message_override():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    try:
        with pytest.raises(
            MultipleInvalid,
            match="explicit message",
        ):
            Schema(IsTrue("explicit message"))(False)
    finally:
        _reset_i18n_translator()


def test_someof_bounds_assertion_uses_runtime_localizer():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    with pytest.raises(AssertionError) as ctx:
        SomeOf(validators=[])

    expected = (
        'localized:when using "SomeOf" you should specify at least one of '
        'min_valid and max_valid'
    )
    assert str(ctx.value) == expected


def test_schema_multiple_errors_use_runtime_localizer():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    try:
        schema = Schema(
            {
                "a": IsTrue(),
                "b": Url(),
                "c": Email(),
            }
        )

        with pytest.raises(MultipleInvalid) as ctx:
            schema({"a": False, "b": "not-an-url", "c": "bad"})

        error_texts = [str(error) for error in ctx.value.errors]
        assert len(error_texts) == 3
        assert any("localized:value was not true" in error for error in error_texts)
        assert any("localized:expected a URL" in error for error in error_texts)
        assert any(
            "localized:expected an email address" in error for error in error_texts
        )
    finally:
        _reset_i18n_translator()


def test_configure_i18n_with_real_mo_file():
    translated = _i18n.configure_i18n(
        localedir=str(I18N_LOCALE_DIR),
        languages=("de",),
        domain="voluptuous",
    )
    assert translated("required key not provided") == I18N_REQUIRED_DE
    assert translated("value was not true") == "wert war nicht wahr"

    _reset_i18n_translator()


def test_de_mo_file_contains_real_translations():
    mo_path = I18N_LOCALE_DIR / "de" / "LC_MESSAGES" / "voluptuous.mo"

    with mo_path.open("rb") as mo_file:
        translation = _i18n._gettext.GNUTranslations(mo_file)

    assert translation.gettext("required key not provided") == I18N_REQUIRED_DE
    assert translation.gettext("value was not true") == "wert war nicht wahr"


def test_fresh_context_and_thread_use_default_translator_after_set_gettext():
    _i18n.set_gettext(lambda message: f"localized:{message}")
    assert _i18n.gettext("value") == "localized:value"

    assert contextvars.Context().run(_i18n.gettext, "value") == "localized:value"

    thread_result: dict[str, str] = {}

    def _collect_thread_value():
        thread_result["value"] = _i18n.gettext("value")

    thread = threading.Thread(target=_collect_thread_value)
    thread.start()
    thread.join()
    assert thread_result["value"] == "localized:value"


def test_configure_i18n_replaces_set_gettext_default():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    translated = _i18n.configure_i18n(
        localedir=str(I18N_LOCALE_DIR),
        languages=("de",),
        domain="voluptuous",
    )

    assert _i18n.gettext("required key not provided") == translated(
        "required key not provided"
    )
    assert contextvars.Context().run(
        _i18n.gettext, "required key not provided"
    ) == translated("required key not provided")

    fresh_thread_result: dict[str, str] = {}

    def _collect_fresh_thread_value():
        fresh_thread_result["value"] = _i18n.gettext("required key not provided")

    fresh_context = contextvars.Context()

    def _collect_in_fresh_context():
        fresh_context.run(_collect_fresh_thread_value)

    fresh_thread = threading.Thread(target=_collect_in_fresh_context)
    fresh_thread.start()
    fresh_thread.join()
    assert fresh_thread_result["value"] == translated("required key not provided")


def test_configure_i18n_preserves_context_override_and_updates_default():
    with _i18n.gettext_scope(lambda message: f"scoped:{message}"):
        translated = _i18n.configure_i18n(
            localedir=str(I18N_LOCALE_DIR),
            languages=("de",),
            domain="voluptuous",
        )

        assert _i18n.gettext("required key not provided") == (
            "scoped:required key not provided"
        )
        assert contextvars.Context().run(
            _i18n.gettext, "required key not provided"
        ) == translated("required key not provided")

        fresh_thread_result: dict[str, str] = {}
        fresh_thread_context = contextvars.Context()

        def _collect_fresh_thread_value():
            fresh_thread_result["value"] = fresh_thread_context.run(
                _i18n.gettext, "required key not provided"
            )

        fresh_thread = threading.Thread(target=_collect_fresh_thread_value)
        fresh_thread.start()
        fresh_thread.join()
        assert fresh_thread_result["value"] == translated("required key not provided")

    assert _i18n.gettext("required key not provided") == translated(
        "required key not provided"
    )


def test_schema_created_before_locale_switch_still_translates_messages():
    schema = Schema({Required("name"): str})
    _i18n.configure_i18n(
        localedir=str(I18N_LOCALE_DIR),
        languages=("de",),
        domain="voluptuous",
    )

    with pytest.raises(MultipleInvalid) as ctx:
        schema({})

    assert I18N_REQUIRED_DE in str(ctx.value)


def test_mapping_error_type_and_format_use_runtime_localizer():
    schema = Schema({"name": int})
    _i18n.set_gettext(lambda message: f"localized:{message}")

    with pytest.raises(MultipleInvalid) as ctx:
        schema({"name": "not-an-int"})

    assert str(ctx.value) == (
        "localized:localized:expected int for localized:dictionary value"
        " @ data['name']"
    )


def test_default_mapping_error_type_uses_runtime_localizer():
    _i18n.set_gettext(lambda message: f"compile:{message}")
    validate_mapping = Schema({})._compile_mapping({"name": int})
    _i18n.set_gettext(lambda message: f"runtime:{message}")

    with pytest.raises(MultipleInvalid) as ctx:
        validate_mapping([], {"name": "not-an-int"}.items(), {})

    assert (
        str(ctx.value)
        == "runtime:runtime:expected int for runtime:mapping value @ data['name']"
    )


def test_object_error_type_uses_runtime_localizer():
    schema = Schema(Object({"value": int}, cls=MyValueClass))
    _i18n.set_gettext(lambda message: f"localized:{message}")

    with pytest.raises(MultipleInvalid) as ctx:
        schema(MyValueClass(value="not-an-int"))

    assert (
        str(ctx.value)
        == "localized:localized:expected int for localized:object value @ data['value']"
    )


def test_invalid_str_error_type_format_defaults_to_existing_english():
    schema = Schema({"age": int})

    with pytest.raises(MultipleInvalid) as ctx:
        schema({"age": "old"})

    assert str(ctx.value) == "expected int for dictionary value @ data['age']"


def test_invalid_str_error_type_format_is_translatable_and_reorderable():
    schema = Schema({"age": int})
    translations = {
        "expected %s": "%s expected",
        "dictionary value": "dict value",
        "%(message)s for %(error_type)s": "%(error_type)s: %(message)s",
    }

    with _i18n.gettext_scope(lambda message: translations.get(message, message)):
        with pytest.raises(MultipleInvalid) as ctx:
            schema({"age": "old"})
        rendered = str(ctx.value)

    assert rendered == "dict value: int expected @ data['age']"


def test_invalid_str_path_fragment_is_not_translated():
    _i18n.set_gettext(lambda message: f"localized:{message}")

    with pytest.raises(MultipleInvalid) as ctx:
        Schema({"name": int})({"name": "not-an-int"})

    assert "localized:expected int" in str(ctx.value)
    assert " @ data['name']" in str(ctx.value)


def test_locale_fixture_does_not_ship_as_package_data(tmp_path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    project_dir = Path(__file__).resolve().parents[2]
    generated_metadata = (
        project_dir / "build",
        project_dir / "voluptuous.egg-info",
    )
    production_path = "voluptuous/locale/de/LC_MESSAGES/voluptuous.mo"
    fixture_path = "voluptuous/tests/fixtures/locale/de/LC_MESSAGES/voluptuous.mo"

    for path in generated_metadata:
        shutil.rmtree(path, ignore_errors=True)

    try:
        sdist = subprocess.run(
            [sys.executable, "setup.py", "sdist", "--dist-dir", str(dist_dir)],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
        )
        if sdist.returncode != 0:
            pytest.fail(
                f"sdist command failed with exit code {sdist.returncode}\n"
                f"stdout:\n{sdist.stdout}\n"
                f"stderr:\n{sdist.stderr}"
            )

        wheel = subprocess.run(
            [sys.executable, "setup.py", "bdist_wheel", "--dist-dir", str(dist_dir)],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
        )
        if wheel.returncode != 0:
            pytest.fail(
                f"bdist_wheel command failed with exit code {wheel.returncode}\n"
                f"stdout:\n{wheel.stdout}\n"
                f"stderr:\n{wheel.stderr}"
            )

        sdist_files = sorted(dist_dir.glob("voluptuous-*.tar.gz"))
        wheel_files = sorted(dist_dir.glob("voluptuous-*.whl"))
        assert sdist_files, f"no sdist found in {dist_dir}"
        assert wheel_files, f"no wheel found in {dist_dir}"

        with tarfile.open(sdist_files[0], "r:gz") as archive:
            archive_names = archive.getnames()
            assert not any(name.endswith(production_path) for name in archive_names)
            assert any(name.endswith(fixture_path) for name in archive_names)

        with zipfile.ZipFile(wheel_files[0]) as archive:
            archive_names = archive.namelist()
            assert not any(name.endswith(production_path) for name in archive_names)
            assert fixture_path not in archive_names
    finally:
        for path in generated_metadata:
            shutil.rmtree(path, ignore_errors=True)


def test_exact_sequence():
    schema = Schema(ExactSequence([int, int]))
    with raises(Invalid):
        schema([1, 2, 3])
    assert schema([1, 2]) == [1, 2]


def test_required():
    """Verify that Required works."""
    schema = Schema({Required('q'): int})
    schema({"q": 123})
    with raises(Invalid, "required key not provided @ data['q']"):
        schema({})


def test_required_key_error_order_is_stable():
    """Missing-required-key errors follow schema declaration order (#484).

    Previously the required keys were stored in a set, so the emitted
    ``MultipleInvalid`` errors came out in an arbitrary, hash-seed-dependent
    order. Using several keys makes an accidental correct ordering on the old
    code astronomically unlikely.
    """
    keys = ['value1', 'value2', 'value3', 'value4', 'value5']
    schema = Schema({Required(k): str for k in keys})
    with pytest.raises(MultipleInvalid) as ctx:
        schema({})
    assert [e.path[0] for e in ctx.value.errors] == keys


def test_extra_with_required():
    """Verify that Required does not break Extra."""
    schema = Schema({Required('toaster'): str, Extra: object})
    r = schema({'toaster': 'blue', 'another_valid_key': 'another_valid_value'})
    assert r == {'toaster': 'blue', 'another_valid_key': 'another_valid_value'}


def test_iterate_candidates():
    """Verify that the order for iterating over mapping candidates is right."""
    schema = {
        "toaster": str,
        Extra: object,
    }
    # toaster should be first.
    from voluptuous.schema_builder import _iterate_mapping_candidates

    assert _iterate_mapping_candidates(schema)[0][0] == 'toaster'


def test_in():
    """Verify that In works."""
    schema = Schema({"color": In(frozenset(["red", "blue", "yellow"]))})
    schema({"color": "blue"})
    with pytest.raises(
        MultipleInvalid,
        match=r"value must be one of \['blue', 'red', 'yellow'\] for dictionary value @ data\['color'\]",
    ) as ctx:
        schema({"color": "orange"})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], InInvalid)


def test_in_unsortable_container():
    """Verify that In works with unsortable container."""
    schema = Schema({"type": In((int, str, float))})
    schema({"type": float})
    with pytest.raises(
        MultipleInvalid,
        match=(
            r"value must be one of \[<class 'float'>, <class 'int'>, <class 'str'>\] for dictionary value "
            r"@ data\['type'\]"
        ),
    ) as ctx:
        schema({"type": 42})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], InInvalid)


def test_not_in():
    """Verify that NotIn works."""
    schema = Schema({"color": NotIn(frozenset(["red", "blue", "yellow"]))})
    schema({"color": "orange"})
    with pytest.raises(
        MultipleInvalid,
        match=(
            r"value must not be one of \['blue', 'red', 'yellow'\] for dictionary "
            r"value @ data\['color'\]"
        ),
    ) as ctx:
        schema({"color": "blue"})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], NotInInvalid)


def test_not_in_unsortable_container():
    """Verify that NotIn works with unsortable container."""
    schema = Schema({"type": NotIn((int, str, float))})
    schema({"type": 42})
    with pytest.raises(
        MultipleInvalid,
        match=(
            r"value must not be one of \[<class 'float'>, <class 'int'>, "
            r"<class 'str'>\] for dictionary value @ data\['type'\]"
        ),
    ) as ctx:
        schema({"type": str})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], NotInInvalid)


def test_contains():
    """Verify contains validation method."""
    schema = Schema({'color': Contains('red')})
    schema({'color': ['blue', 'red', 'yellow']})
    with pytest.raises(
        MultipleInvalid,
        match=r"value is not allowed for dictionary value @ data\['color'\]",
    ) as ctx:
        schema({'color': ['blue', 'yellow']})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], ContainsInvalid)


def test_remove():
    """Verify that Remove works."""
    # remove dict keys
    schema = Schema({"weight": int, Remove("color"): str, Remove("amount"): int})
    out_ = schema({"weight": 10, "color": "red", "amount": 1})
    assert "color" not in out_ and "amount" not in out_

    # remove keys by type
    schema = Schema(
        {
            "weight": float,
            "amount": int,
            # remove str keys with int values
            Remove(str): int,
            # keep str keys with str values
            str: str,
        }
    )
    out_ = schema({"weight": 73.4, "condition": "new", "amount": 5, "left": 2})
    # amount should stay since it's defined
    # other string keys with int values will be removed
    assert "amount" in out_ and "left" not in out_
    # string keys with string values will stay
    assert "condition" in out_

    # remove value from list
    schema = Schema([Remove(1), int])
    out_ = schema([1, 2, 3, 4, 1, 5, 6, 1, 1, 1])
    assert out_ == [2, 3, 4, 5, 6]

    # remove values from list by type
    schema = Schema([1.0, Remove(float), int])
    out_ = schema([1, 2, 1.0, 2.0, 3.0, 4])
    assert out_ == [1, 2, 1.0, 4]


def test_remove_with_error():
    def starts_with_dot(key: str) -> str:
        """Check if key starts with dot."""
        if not key.startswith("."):
            raise Invalid("Key does not start with .")
        return key

    def does_not_start_with_dot(key: str) -> str:
        """Check if key does not start with dot."""
        if key.startswith("."):
            raise Invalid("Key starts with .")
        return key

    schema = Schema(
        {
            Remove(All(str, starts_with_dot)): object,
            does_not_start_with_dot: Any(None),
        }
    )
    out_ = schema({".remove": None, "ok": None})
    assert ".remove" not in out_ and "ok" in out_


def test_extra_empty_errors():
    schema = Schema({'a': {Extra: object}}, required=True)
    schema({'a': {}})


def test_literal():
    """Test with Literal"""

    schema = Schema([Literal({"a": 1}), Literal({"b": 1})])
    schema([{"a": 1}])
    schema([{"b": 1}])
    schema([{"a": 1}, {"b": 1}])

    with pytest.raises(
        MultipleInvalid, match=r"\{'c': 1\} not match for \{'b': 1\} @ data\[0\]"
    ) as ctx:
        schema([{"c": 1}])
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], LiteralInvalid)

    schema = Schema(Literal({"a": 1}))
    with pytest.raises(
        MultipleInvalid, match=r"\{'b': 1\} not match for \{'a': 1\}"
    ) as ctx:
        schema({"b": 1})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], LiteralInvalid)


def test_class():
    class C1:
        pass

    schema = Schema(C1)
    schema(C1())

    with pytest.raises(MultipleInvalid, match=r"expected C1") as ctx:
        schema(None)
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], TypeInvalid)


def test_email_validation():
    """Test with valid email address"""
    schema = Schema({"email": Email()})
    out_ = schema({"email": "example@example.com"})

    assert 'example@example.com"', out_.get("url")


def test_email_validation_with_none():
    """Test with invalid None email address"""
    schema = Schema({"email": Email()})
    with pytest.raises(
        MultipleInvalid,
        match=r"expected an email address for dictionary value @ data\['email'\]",
    ) as ctx:
        schema({"email": None})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], EmailInvalid)


def test_email_validation_with_empty_string():
    """Test with empty string email address"""
    schema = Schema({"email": Email()})
    with pytest.raises(
        MultipleInvalid,
        match=r"expected an email address for dictionary value @ data\['email'\]",
    ) as ctx:
        schema({"email": ''})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], EmailInvalid)


def test_email_validation_without_host():
    """Test with empty host name in email address"""
    schema = Schema({"email": Email()})
    with pytest.raises(
        MultipleInvalid,
        match=r"expected an email address for dictionary value @ data\['email'\]",
    ) as ctx:
        schema({"email": 'a@.com'})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], EmailInvalid)


def test_invalid_repr_includes_path_and_type():
    """`repr(Invalid)` should surface the same context as `str`, like MultipleInvalid does."""
    with pytest.raises(MultipleInvalid) as ctx:
        Schema({'k': int})({'k': 'x'})
    error = ctx.value.errors[0]
    assert isinstance(error, TypeInvalid)
    # Previously repr fell back to the default and dropped the path/type.
    assert (
        repr(error) == "TypeInvalid(\"expected int for dictionary value @ data['k']\")"
    )
    # The nested error reprs surface in the MultipleInvalid repr too.
    assert repr(error) in repr(ctx.value)


@pytest.mark.parametrize(
    'input_value', ['john@voluptuous.com>', 'john!@voluptuous.org!@($*!']
)
def test_email_validation_with_bad_data(input_value: str):
    """Test with bad data in email address"""
    schema = Schema({"email": Email()})
    with pytest.raises(
        MultipleInvalid,
        match=r"expected an email address for dictionary value @ data\['email'\]",
    ) as ctx:
        schema({"email": input_value})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], EmailInvalid)


def test_fqdn_url_validation():
    """Test with valid fully qualified domain name URL"""
    schema = Schema({"url": FqdnUrl()})
    out_ = schema({"url": "http://example.com/"})

    assert 'http://example.com/', out_.get("url")


@pytest.mark.parametrize(
    'input_value',
    [
        pytest.param("http://localhost/", id="without domain name"),
        pytest.param(None, id="None"),
        pytest.param("", id="empty string"),
        pytest.param("http://", id="empty host"),
    ],
)
def test_fqdn_url_validation_with_bad_data(input_value):
    schema = Schema({"url": FqdnUrl()})
    with pytest.raises(
        MultipleInvalid,
        match=r"expected a fully qualified domain name URL for dictionary value @ data\['url'\]",
    ) as ctx:
        schema({"url": input_value})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], UrlInvalid)


def test_url_validation():
    """Test with valid URL"""
    schema = Schema({"url": Url()})
    out_ = schema({"url": "http://example.com/"})

    assert 'http://example.com/', out_.get("url")


@pytest.mark.parametrize(
    'input_value',
    [
        pytest.param(None, id="None"),
        pytest.param("", id="empty string"),
        pytest.param("http://", id="empty host"),
    ],
)
def test_url_validation_with_bad_data(input_value):
    schema = Schema({"url": Url()})
    with pytest.raises(
        MultipleInvalid, match=r"expected a URL for dictionary value @ data\['url'\]"
    ) as ctx:
        schema({"url": input_value})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], UrlInvalid)


def test_copy_dict_undefined():
    """Test with a copied dictionary"""
    fields = {Required("foo"): int}
    copied_fields = copy.deepcopy(fields)

    schema = Schema(copied_fields)

    # This used to raise a `TypeError` because the instance of `Undefined`
    # was a copy, so object comparison would not work correctly.
    try:
        schema({"foo": "bar"})
    except Exception as e:
        assert isinstance(e, MultipleInvalid)


def test_sorting():
    """Expect alphabetic sorting"""
    foo = Required('foo')
    bar = Required('bar')
    items = [foo, bar]
    expected = [bar, foo]
    result = sorted(items)
    assert result == expected


def test_schema_extend():
    """Verify that Schema.extend copies schema keys from both."""

    base = Schema({'a': int}, required=True)
    extension = {'b': str}
    extended = base.extend(extension)

    assert base.schema == {'a': int}
    assert extension == {'b': str}
    assert extended.schema == {'a': int, 'b': str}
    assert extended.required == base.required
    assert extended.extra == base.extra
    assert isinstance(extended, Schema)


def test_schema_extend_with_schema_instance():
    """Verify that Schema.extend accepts a Schema wrapping a dictionary."""

    base = Schema({'a': int})
    extension = Schema({'b': str})
    extended = base.extend(extension)

    assert base.schema == {'a': int}
    assert extension.schema == {'b': str}
    assert extended.schema == {'a': int, 'b': str}


def test_schema_extend_with_required_schema_instance():
    """Verify that Schema.extend preserves required keys from a Schema."""

    base = Schema({'a': int})
    extension = Schema({'b': str}, required=True)
    extended = base.extend(extension)

    keys = list(extended.schema)
    assert isinstance(keys[1], Required)
    assert keys[1].schema == 'b'

    with pytest.raises(MultipleInvalid, match="required key not provided"):
        extended({'a': 1})


def test_schema_extend_with_optional_schema_instance_required_base():
    """Verify that Schema.extend preserves optional keys from a Schema."""

    base = Schema({'a': int}, required=True)
    extension = Schema({'b': str}, required=False)
    extended = base.extend(extension)

    keys = list(extended.schema)
    assert isinstance(keys[1], Optional)
    assert keys[1].schema == 'b'
    assert extended({'a': 1}) == {'a': 1}


def test_schema_extend_with_schema_instance_preserves_markers():
    """Verify that Schema.extend preserves explicit marker keys."""

    required = Required('required')
    optional = Optional('optional')
    remove = Remove('remove')
    extension = Schema(
        {required: int, optional: str, remove: object, Extra: object}, required=True
    )
    extended = Schema({}).extend(extension)
    keys = list(extended.schema)

    assert any(key is required for key in keys)
    assert any(key is optional for key in keys)
    assert any(key is remove for key in keys)
    assert any(key is Extra for key in keys)


def test_schema_extend_with_schema_instance_preserves_nested_required():
    """Verify that Schema.extend preserves nested required keys from a Schema."""

    base = Schema({})
    extension = Schema({'parent': {'child': int}}, required=True)
    extended = base.extend(extension)

    parent_key = list(extended.schema)[0]
    child_key = list(extended.schema[parent_key])[0]
    assert isinstance(parent_key, Required)
    assert isinstance(child_key, Required)

    with pytest.raises(MultipleInvalid, match="required key not provided"):
        extended({'parent': {}})


def test_schema_extend_with_schema_instance_preserves_nested_optional():
    """Verify that Schema.extend preserves nested optional keys from a Schema."""

    base = Schema({'a': int}, required=True)
    extension = Schema({'parent': {'child': int}}, required=False)
    extended = base.extend(extension)

    parent_key = list(extended.schema)[1]
    child_key = list(extended.schema[parent_key])[0]
    assert isinstance(parent_key, Optional)
    assert isinstance(child_key, Optional)
    assert extended({'a': 1, 'parent': {}}) == {'a': 1, 'parent': {}}


def test_schema_extend_with_schema_instance_rejects_extra_mismatch():
    """Verify that Schema.extend rejects incompatible extra settings."""

    base = Schema({}, extra=ALLOW_EXTRA)
    extension = Schema({'b': str})

    with pytest.raises(SchemaError, match='cannot preserve extra'):
        base.extend(extension)


def test_schema_extend_with_non_dictionary_schema_instance_fails():
    """Verify that Schema.extend rejects a Schema wrapping a non-dictionary."""

    base = Schema({'a': int})
    extension = Schema([int])

    with pytest.raises(AssertionError, match='Both schemas must be dictionary-based'):
        base.extend(extension)


def test_schema_extend_overrides():
    """Verify that Schema.extend can override required/extra parameters."""
    base = Schema({'a': int}, required=True)
    extended = base.extend({'b': str}, required=False, extra=ALLOW_EXTRA)

    assert base.required is True
    assert base.extra == PREVENT_EXTRA
    assert extended.required is False
    assert extended.extra == ALLOW_EXTRA


def test_schema_extend_key_swap():
    """Verify that Schema.extend can replace keys, even when different markers are used"""
    base = Schema({Optional('a'): int})
    extension = {Required('a'): int}
    extended = base.extend(extension)

    assert len(base.schema) == 1
    assert isinstance(list(base.schema)[0], Optional)
    assert len(extended.schema) == 1
    assert list(extended.schema)[0]


def test_subschema_extension():
    """Verify that Schema.extend adds and replaces keys in a subschema"""
    base = Schema({'a': {'b': int, 'c': float}})
    extension = {'d': str, 'a': {'b': str, 'e': int}}
    extended = base.extend(extension)

    assert base.schema == {'a': {'b': int, 'c': float}}
    assert extension == {'d': str, 'a': {'b': str, 'e': int}}
    assert extended.schema == {'a': {'b': str, 'c': float, 'e': int}, 'd': str}


def test_schema_extend_handles_schema_subclass():
    """Verify that Schema.extend handles a subclass of Schema"""

    class S(Schema):
        pass

    base = S({Required('a'): int})
    extension = {Optional('b'): str}
    extended = base.extend(extension)

    expected_schema = {Required('a'): int, Optional('b'): str}
    assert extended.schema == expected_schema
    assert isinstance(extended, S)


def test_schema_extend_with_schema_instance_handles_schema_subclass():
    """Verify that Schema.extend preserves subclass type with a Schema argument."""

    class S(Schema):
        pass

    base = S({Required('a'): int})
    extension = Schema({Optional('b'): str})
    extended = base.extend(extension)

    expected_schema = {Required('a'): int, Optional('b'): str}
    assert extended.schema == expected_schema
    assert isinstance(extended, S)


def test_equality():
    assert Schema('foo') == Schema('foo')

    assert Schema(['foo', 'bar', 'baz']) == Schema(['foo', 'bar', 'baz'])

    # Ensure two Schemas w/ two equivalent dicts initialized in a different
    # order are considered equal.
    dict_a = {}
    dict_a['foo'] = 1
    dict_a['bar'] = 2
    dict_a['baz'] = 3

    dict_b = {}
    dict_b['baz'] = 3
    dict_b['bar'] = 2
    dict_b['foo'] = 1

    assert Schema(dict_a) == Schema(dict_b)


def test_equality_negative():
    """Verify that Schema objects are not equal to string representations"""
    assert not Schema('foo') == 'foo'

    assert not Schema(['foo', 'bar']) == "['foo', 'bar']"
    assert not Schema(['foo', 'bar']) == Schema("['foo', 'bar']")

    assert not Schema({'foo': 1, 'bar': 2}) == "{'foo': 1, 'bar': 2}"
    assert not Schema({'foo': 1, 'bar': 2}) == Schema("{'foo': 1, 'bar': 2}")


def test_inequality():
    assert Schema('foo') != 'foo'

    assert Schema(['foo', 'bar']) != "['foo', 'bar']"
    assert Schema(['foo', 'bar']) != Schema("['foo', 'bar']")

    assert Schema({'foo': 1, 'bar': 2}) != "{'foo': 1, 'bar': 2}"
    assert Schema({'foo': 1, 'bar': 2}) != Schema("{'foo': 1, 'bar': 2}")


def test_inequality_negative():
    assert not Schema('foo') != Schema('foo')

    assert not Schema(['foo', 'bar', 'baz']) != Schema(['foo', 'bar', 'baz'])

    # Ensure two Schemas w/ two equivalent dicts initialized in a different
    # order are considered equal.
    dict_a = {}
    dict_a['foo'] = 1
    dict_a['bar'] = 2
    dict_a['baz'] = 3

    dict_b = {}
    dict_b['baz'] = 3
    dict_b['bar'] = 2
    dict_b['foo'] = 1

    assert not Schema(dict_a) != Schema(dict_b)


def test_repr():
    """Verify that __repr__ returns valid Python expressions"""
    match = Match('a pattern', msg='message')
    replace = Replace('you', 'I', msg='you and I')
    range_ = Range(
        min=0, max=42, min_included=False, max_included=False, msg='number not in range'
    )
    coerce_ = Coerce(int, msg="moo")
    all_ = All('10', Coerce(int), msg='all msg')
    maybe_int = Maybe(int)

    assert repr(match) == "Match('a pattern', msg='message')"
    assert repr(replace) == "Replace('you', 'I', msg='you and I')"
    assert (
        repr(range_)
        == "Range(min=0, max=42, min_included=False, max_included=False, msg='number not in range')"
    )
    assert repr(coerce_) == "Coerce(int, msg='moo')"
    assert repr(all_) == "All('10', Coerce(int, msg=None), msg='all msg')"
    assert repr(maybe_int) == "Any(None, %s, msg=None)" % str(int)


def test_list_validation_messages():
    """Make sure useful error messages are available"""

    def is_even(value):
        if value % 2:
            raise Invalid('%i is not even' % value)
        return value

    schema = Schema(dict(even_numbers=[All(int, is_even)]))

    with pytest.raises(
        MultipleInvalid, match=r"3 is not even @ data\['even_numbers'\]\[0\]"
    ) as ctx:
        schema(dict(even_numbers=[3]))

    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], Invalid)
    assert str(ctx.value.errors[0]) == "3 is not even @ data['even_numbers'][0]"


def test_nested_multiple_validation_errors():
    """Make sure useful error messages are available"""

    def is_even(value):
        if value % 2:
            raise Invalid('%i is not even' % value)
        return value

    schema = Schema(dict(even_numbers=All([All(int, is_even)], Length(min=1))))

    with pytest.raises(
        MultipleInvalid, match=r"3 is not even @ data\['even_numbers'\]\[0\]"
    ) as ctx:
        schema(dict(even_numbers=[3]))

    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], Invalid)
    assert str(ctx.value.errors[0]) == "3 is not even @ data['even_numbers'][0]"


def test_humanize_error():
    data = {'a': 'not an int', 'b': [123]}
    schema = Schema({'a': int, 'b': [str]})
    with pytest.raises(MultipleInvalid) as ctx:
        schema(data)
    assert len(ctx.value.errors) == 2
    assert humanize_error(data, ctx.value) == (
        "expected int for dictionary value @ data['a']. Got 'not an int'\nexpected str @ data['b'][0]. Got 123"
    )


def test_fix_157():
    s = Schema(All([Any('one', 'two', 'three')]), Length(min=1))
    assert ['one'] == s(['one'])
    with pytest.raises(MultipleInvalid):
        s(['four'])


def test_range_inside():
    s = Schema(Range(min=0, max=10))
    assert 5 == s(5)


def test_range_outside():
    s = Schema(Range(min=0, max=10))
    with pytest.raises(MultipleInvalid):
        s(12)
    with pytest.raises(MultipleInvalid):
        s(-1)


def test_range_no_upper_limit():
    s = Schema(Range(min=0))
    assert 123 == s(123)
    with pytest.raises(MultipleInvalid):
        s(-1)


def test_range_no_lower_limit():
    s = Schema(Range(max=10))
    assert -1 == s(-1)
    with pytest.raises(MultipleInvalid):
        s(123)


def test_range_excludes_nan():
    s = Schema(Range(min=0, max=10))
    pytest.raises(MultipleInvalid, s, float('nan'))


def test_range_excludes_none():
    s = Schema(Range(min=0, max=10))
    pytest.raises(MultipleInvalid, s, None)


def test_range_excludes_string():
    s = Schema(Range(min=0, max=10))
    with pytest.raises(MultipleInvalid):
        s("abc")


def test_range_excludes_unordered_object():
    class MyObject(object):
        pass

    s = Schema(Range(min=0, max=10))
    pytest.raises(MultipleInvalid, s, MyObject())


def test_clamp_inside():
    s = Schema(Clamp(min=1, max=10))
    assert 5 == s(5)


def test_clamp_above():
    s = Schema(Clamp(min=1, max=10))
    assert 10 == s(12)


def test_clamp_below():
    s = Schema(Clamp(min=1, max=10))
    assert 1 == s(-3)


def test_clamp_invalid():
    s = Schema(Clamp(min=1, max=10))
    with pytest.raises(MultipleInvalid):
        s(None)
    with pytest.raises(MultipleInvalid):
        s("abc")


def test_length_ok():
    v1 = ['a', 'b', 'c']
    s = Schema(Length(min=1, max=10))
    assert v1 == s(v1)
    v2 = "abcde"
    assert v2 == s(v2)


def test_length_too_short():
    v1 = []
    s = Schema(Length(min=1, max=10))
    with pytest.raises(MultipleInvalid):
        s(v1)
    with pytest.raises(MultipleInvalid):
        v2 = ''
        s(v2)


def test_length_too_long():
    v = ['a', 'b', 'c']
    s = Schema(Length(min=0, max=2))
    with pytest.raises(MultipleInvalid):
        s(v)


def test_length_invalid():
    v = None
    s = Schema(Length(min=0, max=2))
    with pytest.raises(MultipleInvalid):
        s(v)


def test_equal():
    s = Schema(Equal(1))
    s(1)
    pytest.raises(Invalid, s, 2)
    s = Schema(Equal('foo'))
    s('foo')
    pytest.raises(Invalid, s, 'bar')
    s = Schema(Equal([1, 2]))
    s([1, 2])
    pytest.raises(Invalid, s, [])
    pytest.raises(Invalid, s, [1, 2, 3])
    # Evaluates exactly, not through validators
    s = Schema(Equal(str))
    pytest.raises(Invalid, s, 'foo')


def test_unordered():
    # Any order is OK
    s = Schema(Unordered([2, 1]))
    s([2, 1])
    s([1, 2])
    # Amount of errors is OK
    pytest.raises(Invalid, s, [2, 0])
    pytest.raises(MultipleInvalid, s, [0, 0])
    # Different length is NOK
    pytest.raises(Invalid, s, [1])
    pytest.raises(Invalid, s, [1, 2, 0])
    pytest.raises(MultipleInvalid, s, [1, 2, 0, 0])
    # Other type than list or tuple is NOK
    pytest.raises(Invalid, s, 'foo')
    pytest.raises(Invalid, s, 10)
    # Validators are evaluated through as schemas
    s = Schema(Unordered([int, str]))
    s([1, '2'])
    s(['1', 2])
    s = Schema(Unordered([{'foo': int}, []]))
    s([{'foo': 3}, []])
    # Most accurate validators must be positioned on left
    s = Schema(Unordered([int, 3]))
    pytest.raises(Invalid, s, [3, 2])
    s = Schema(Unordered([3, int]))
    s([3, 2])


def test_maybe():
    s = Schema(Maybe(int))
    assert s(1) == 1
    assert s(None) is None
    pytest.raises(Invalid, s, 'foo')

    s = Schema(Maybe({str: Coerce(int)}))
    assert s({'foo': '100'}) == {'foo': 100}
    assert s(None) is None
    pytest.raises(Invalid, s, {'foo': 'bar'})


def test_maybe_accepts_msg():
    s = Schema(Maybe(int, msg='int or None expected'))
    with raises(MultipleInvalid, 'int or None expected'):
        assert s([])


def test_maybe_returns_default_error():
    schema = Schema(Maybe(Range(1, 2)))

    # The following should be valid
    schema(None)
    schema(1)
    schema(2)

    try:
        # Should trigger a MultipleInvalid exception
        schema(3)
    except MultipleInvalid as e:
        assert str(e) == "not a valid value"
    else:
        assert False, "Did not raise correct Invalid"


def test_schema_empty_list():
    s = Schema([])
    s([])

    try:
        s([123])
    except MultipleInvalid as e:
        assert str(e) == "not a valid value @ data[123]"
    else:
        assert False, "Did not raise correct Invalid"

    try:
        s({'var': 123})
    except MultipleInvalid as e:
        assert str(e) == "expected a list"
    else:
        assert False, "Did not raise correct Invalid"


def test_schema_empty_dict():
    s = Schema({})
    s({})

    try:
        s({'var': 123})
    except MultipleInvalid as e:
        assert str(e) == "extra keys not allowed @ data['var']"
    else:
        assert False, "Did not raise correct Invalid"

    try:
        s([123])
    except MultipleInvalid as e:
        assert str(e) == "expected a dictionary"
    else:
        assert False, "Did not raise correct Invalid"


def test_schema_empty_dict_key():
    """https://github.com/alecthomas/voluptuous/pull/434"""
    s = Schema({'var': []})
    s({'var': []})

    try:
        s({'var': [123]})
    except MultipleInvalid as e:
        assert str(e) == "not a valid value for dictionary value @ data['var']"
    else:
        assert False, "Did not raise correct Invalid"


def test_schema_decorator_match_with_args():
    @validate(int)
    def fn(arg):
        return arg

    fn(1)


def test_schema_decorator_unmatch_with_args():
    @validate(int)
    def fn(arg):
        return arg

    pytest.raises(Invalid, fn, 1.0)


def test_schema_decorator_match_with_kwargs():
    @validate(arg=int)
    def fn(arg):
        return arg

    fn(1)


def test_schema_decorator_unmatch_with_kwargs():
    @validate(arg=int)
    def fn(arg):
        return arg

    pytest.raises(Invalid, fn, 1.0)


def test_schema_decorator_match_return_with_args():
    @validate(int, __return__=int)
    def fn(arg):
        return arg

    fn(1)


def test_schema_decorator_unmatch_return_with_args():
    @validate(int, __return__=int)
    def fn(arg):
        return "hello"

    pytest.raises(Invalid, fn, 1)


def test_schema_decorator_match_return_with_kwargs():
    @validate(arg=int, __return__=int)
    def fn(arg):
        return arg

    fn(1)


def test_schema_decorator_unmatch_return_with_kwargs():
    @validate(arg=int, __return__=int)
    def fn(arg):
        return "hello"

    pytest.raises(Invalid, fn, 1)


def test_schema_decorator_return_only_match():
    @validate(__return__=int)
    def fn(arg):
        return arg

    fn(1)


def test_schema_decorator_return_only_unmatch():
    @validate(__return__=int)
    def fn(arg):
        return "hello"

    pytest.raises(Invalid, fn, 1)


def test_schema_decorator_partial_match_called_with_args():
    @validate(arg1=int)
    def fn(arg1, arg2):
        return arg1

    fn(1, "foo")


def test_schema_decorator_partial_unmatch_called_with_args():
    @validate(arg1=int)
    def fn(arg1, arg2):
        return arg1

    pytest.raises(Invalid, fn, "bar", "foo")


def test_schema_decorator_partial_match_called_with_kwargs():
    @validate(arg2=int)
    def fn(arg1, arg2):
        return arg1

    fn(arg1="foo", arg2=1)


def test_schema_decorator_partial_unmatch_called_with_kwargs():
    @validate(arg2=int)
    def fn(arg1, arg2):
        return arg1

    pytest.raises(Invalid, fn, arg1=1, arg2="foo")


def test_number_validation_with_string():
    """Test with Number with string"""
    schema = Schema({"number": Number(precision=6, scale=2)})
    try:
        schema({"number": 'teststr'})
    except MultipleInvalid as e:
        assert (
            str(e)
            == "Value must be a number enclosed with string for dictionary value @ data['number']"
        )
    else:
        assert False, "Did not raise Invalid for String"


def test_number_validation_with_non_numeric():
    """Non-numeric input raises Invalid, like an unparsable string does."""
    schema = Schema({"number": Number(precision=6, scale=2)})
    for value in (None, {}, [], (), b'x'):
        try:
            schema({"number": value})
        except MultipleInvalid as e:
            assert (
                str(e)
                == "Value must be a number enclosed with string for dictionary value @ data['number']"
            )
        else:
            assert False, "Did not raise Invalid for %r" % (value,)


def test_number_validation_with_infinity_and_nan():
    """Non-finite input raises Invalid, not a raw TypeError."""
    schema = Schema({"number": Number(precision=6, scale=2)})
    for value in ('Infinity', '-Infinity', 'NaN'):
        try:
            schema({"number": value})
        except MultipleInvalid as e:
            assert (
                str(e)
                == "Value must be a number enclosed with string for dictionary value @ data['number']"
            )
        else:
            assert False, "Did not raise Invalid for %s" % value


def test_number_validation_with_invalid_precision_invalid_scale():
    """Test with Number with invalid precision and scale"""
    schema = Schema({"number": Number(precision=6, scale=2)})
    try:
        schema({"number": '123456.712'})
    except MultipleInvalid as e:
        assert (
            str(e)
            == "Precision must be equal to 6, and Scale must be equal to 2 for dictionary value @ data['number']"
        )
    else:
        assert False, "Did not raise Invalid for String"


def test_number_validation_with_valid_precision_scale_yield_decimal_true():
    """Test with Number with valid precision and scale"""
    schema = Schema({"number": Number(precision=6, scale=2, yield_decimal=True)})
    out_ = schema({"number": '1234.00'})
    assert float(out_.get("number")) == 1234.00


def test_number_when_precision_scale_none_yield_decimal_true():
    """Test with Number with no precision and scale"""
    schema = Schema({"number": Number(yield_decimal=True)})
    out_ = schema({"number": '12345678901234'})
    assert out_.get("number") == 12345678901234


def test_number_when_precision_none_n_valid_scale_case1_yield_decimal_true():
    """Test with Number with no precision and valid scale case 1"""
    schema = Schema({"number": Number(scale=2, yield_decimal=True)})
    out_ = schema({"number": '123456789.34'})
    assert float(out_.get("number")) == 123456789.34


def test_number_when_precision_none_n_valid_scale_case2_yield_decimal_true():
    """Test with Number with no precision and valid scale case 2 with zero in decimal part"""
    schema = Schema({"number": Number(scale=2, yield_decimal=True)})
    out_ = schema({"number": '123456789012.00'})
    assert float(out_.get("number")) == 123456789012.00


def test_number_when_precision_none_n_invalid_scale_yield_decimal_true():
    """Test with Number with no precision and invalid scale"""
    schema = Schema({"number": Number(scale=2, yield_decimal=True)})
    try:
        schema({"number": '12345678901.234'})
    except MultipleInvalid as e:
        assert (
            str(e) == "Scale must be equal to 2 for dictionary value @ data['number']"
        )
    else:
        assert False, "Did not raise Invalid for String"


def test_number_when_valid_precision_n_scale_none_yield_decimal_true():
    """Test with Number with no precision and valid scale"""
    schema = Schema({"number": Number(precision=14, yield_decimal=True)})
    out_ = schema({"number": '1234567.8901234'})
    assert float(out_.get("number")) == 1234567.8901234


def test_number_when_invalid_precision_n_scale_none_yield_decimal_true():
    """Test with Number with no precision and invalid scale"""
    schema = Schema({"number": Number(precision=14, yield_decimal=True)})
    try:
        schema({"number": '12345674.8901234'})
    except MultipleInvalid as e:
        assert (
            str(e)
            == "Precision must be equal to 14 for dictionary value @ data['number']"
        )
    else:
        assert False, "Did not raise Invalid for String"


def test_number_validation_with_valid_precision_scale_yield_decimal_false():
    """Test with Number with valid precision, scale and no yield_decimal"""
    schema = Schema({"number": Number(precision=6, scale=2, yield_decimal=False)})
    out_ = schema({"number": '1234.00'})
    assert out_.get("number") == '1234.00'


def test_named_tuples_validate_as_tuples():
    NT = collections.namedtuple('NT', ['a', 'b'])
    nt = NT(1, 2)
    t = (1, 2)

    Schema((int, int))(nt)
    Schema((int, int))(t)
    Schema(NT(int, int))(nt)
    Schema(NT(int, int))(t)


def test_datetime():
    schema = Schema({"datetime": Datetime()})
    schema({"datetime": "2016-10-24T14:01:57.102152Z"})
    pytest.raises(MultipleInvalid, schema, {"datetime": "2016-10-24T14:01:57"})


def test_date():
    schema = Schema({"date": Date()})
    schema({"date": "2016-10-24"})
    pytest.raises(MultipleInvalid, schema, {"date": "2016-10-24Z"})


def test_date_custom_format():
    schema = Schema({"date": Date("%Y%m%d")})
    schema({"date": "20161024"})
    pytest.raises(MultipleInvalid, schema, {"date": "2016-10-24"})


def test_ordered_dict():
    if not hasattr(collections, 'OrderedDict'):
        # collections.OrderedDict was added in Python2.7; only run if present
        return
    schema = Schema({Number(): Number()})  # x, y pairs (for interpolation or something)
    data = collections.OrderedDict(
        [
            (5.0, 3.7),
            (24.0, 8.7),
            (43.0, 1.5),
            (62.0, 2.1),
            (71.5, 6.7),
            (90.5, 4.1),
            (109.0, 3.9),
        ]
    )
    out = schema(data)
    assert isinstance(out, collections.OrderedDict), 'Collection is no longer ordered'
    assert data.keys() == out.keys(), 'Order is not consistent'


def test_marker_hashable():
    """Verify that you can get schema keys, even if markers were used"""
    definition = {
        Required('x'): int,
        Optional('y'): float,
        Remove('j'): int,
        Remove(int): str,
        int: int,
    }
    assert definition.get('x') == int
    assert definition.get('y') == float
    assert Required('x') == Required('x')
    assert Required('x') != Required('y')
    assert hash(Required('x').schema) == hash(Required('x'))
    # Remove markers are not hashable
    assert definition.get('j') is None


def test_schema_infer():
    schema = Schema.infer({'str': 'foo', 'bool': True, 'int': 42, 'float': 3.14})
    assert schema == Schema(
        {
            Required('str'): str,
            Required('bool'): bool,
            Required('int'): int,
            Required('float'): float,
        }
    )


def test_schema_infer_dict():
    schema = Schema.infer({'a': {'b': {'c': 'foo'}}})

    assert schema == Schema({Required('a'): {Required('b'): {Required('c'): str}}})


def test_schema_infer_list():
    schema = Schema.infer({'list': ['foo', True, 42, 3.14]})

    assert schema == Schema({Required('list'): [str, bool, int, float]})


def test_schema_infer_scalar():
    assert Schema.infer('foo') == Schema(str)
    assert Schema.infer(True) == Schema(bool)
    assert Schema.infer(42) == Schema(int)
    assert Schema.infer(3.14) == Schema(float)
    assert Schema.infer({}) == Schema(dict)
    assert Schema.infer([]) == Schema(list)


def test_schema_infer_accepts_kwargs():
    schema = Schema.infer({'str': 'foo', 'bool': True}, required=False, extra=True)

    # Subset of schema should be acceptable thanks to required=False.
    schema({'bool': False})

    # Keys that are in schema should still match required types.
    try:
        schema({'str': 42})
    except Invalid:
        pass
    else:
        assert False, 'Did not raise Invalid for Number'

    # Extra fields should be acceptable thanks to extra=True.
    schema({'str': 'bar', 'int': 42})


def test_validation_performance():
    """
    This test comes to make sure the validation complexity of dictionaries is done in a linear time.
    To achieve this a custom marker is used in the scheme that counts each time it is evaluated.
    By doing so we can determine if the validation is done in linear complexity.
    Prior to issue https://github.com/alecthomas/voluptuous/issues/259 this was exponential.
    """
    num_of_keys = 1000

    schema_dict = {}
    data = {}
    data_extra_keys = {}

    counter = [0]

    class CounterMarker(Marker):
        def __call__(self, *args, **kwargs):
            counter[0] += 1
            return super(CounterMarker, self).__call__(*args, **kwargs)

    for i in range(num_of_keys):
        schema_dict[CounterMarker(str(i))] = str
        data[str(i)] = str(i)
        data_extra_keys[str(i * 2)] = str(
            i
        )  # half of the keys are present, and half aren't

    schema = Schema(schema_dict, extra=ALLOW_EXTRA)

    schema(data)

    assert counter[0] <= num_of_keys, "Validation complexity is not linear! %s > %s" % (
        counter[0],
        num_of_keys,
    )

    counter[0] = 0  # reset counter
    schema(data_extra_keys)

    assert counter[0] <= num_of_keys, "Validation complexity is not linear! %s > %s" % (
        counter[0],
        num_of_keys,
    )


def test_IsDir():
    schema = Schema(IsDir())
    pytest.raises(MultipleInvalid, schema, 3)
    schema(os.path.dirname(os.path.abspath(__file__)))


def test_IsFile():
    schema = Schema(IsFile())
    pytest.raises(MultipleInvalid, schema, 3)
    schema(os.path.abspath(__file__))


def test_PathExists():
    schema = Schema(PathExists())
    pytest.raises(MultipleInvalid, schema, 3)
    schema(os.path.abspath(__file__))


def test_description():
    marker = Marker(Schema(str), description='Hello')
    assert marker.description == 'Hello'

    optional = Optional('key', description='Hello')
    assert optional.description == 'Hello'

    exclusive = Exclusive('alpha', 'angles', description='Hello')
    assert exclusive.description == 'Hello'

    inclusive = Inclusive('alpha', 'angles', description='Hello')
    assert inclusive.description == 'Hello'

    required = Required('key', description='Hello')
    assert required.description == 'Hello'


def test_SomeOf_min_validation():
    validator = All(
        Length(min=8),
        SomeOf(
            min_valid=3,
            validators=[
                Match(r'.*[A-Z]', 'no uppercase letters'),
                Match(r'.*[a-z]', 'no lowercase letters'),
                Match(r'.*[0-9]', 'no numbers'),
                Match(r'.*[$@$!%*#?&^:;/<,>|{}()\-\'._+=]', 'no symbols'),
            ],
        ),
    )

    validator('ffe532A1!')
    with raises(MultipleInvalid, 'length of value must be at least 8'):
        validator('a')

    with raises(MultipleInvalid, 'no uppercase letters, no lowercase letters'):
        validator('1232!#4111')

    with raises(MultipleInvalid, 'no lowercase letters, no symbols'):
        validator('3A34SDEF5')


def test_SomeOf_max_validation():
    validator = SomeOf(
        max_valid=2,
        validators=[
            Match(r'.*[A-Z]', 'no uppercase letters'),
            Match(r'.*[a-z]', 'no lowercase letters'),
            Match(r'.*[0-9]', 'no numbers'),
        ],
        msg='max validation test failed',
    )

    validator('Aa')
    with raises(TooManyValid, 'max validation test failed'):
        validator('Aa1')


def test_self_validation():
    schema = Schema({"number": int, "follow": Self})
    with raises(MultipleInvalid):
        schema({"number": "abc"})

    with raises(MultipleInvalid):
        schema({"follow": {"number": '123456.712'}})

    schema({"follow": {"number": 123456}})
    schema({"follow": {"follow": {"number": 123456}}})


def test_any_error_has_path():
    """https://github.com/alecthomas/voluptuous/issues/347"""
    s = Schema({Optional('q'): int, Required('q2'): Any(int, msg='toto')})

    with pytest.raises(MultipleInvalid) as ctx:
        s({'q': 'str', 'q2': 'tata'})

    assert (
        ctx.value.errors[0].path == ['q'] and ctx.value.errors[1].path == ['q2']
    ) or (ctx.value.errors[1].path == ['q'] and ctx.value.errors[0].path == ['q2'])


def test_all_error_has_path():
    """https://github.com/alecthomas/voluptuous/issues/347"""
    s = Schema(
        {
            Optional('q'): int,
            Required('q2'): All([str, Length(min=10)], msg='toto'),
        }
    )
    with pytest.raises(MultipleInvalid) as ctx:
        s({'q': 'str', 'q2': 12})

    assert len(ctx.value.errors) == 2
    assert (
        isinstance(ctx.value.errors[0], TypeInvalid)
        and isinstance(ctx.value.errors[1], AllInvalid)
    ) or (
        isinstance(ctx.value.errors[1], TypeInvalid)
        and isinstance(ctx.value.errors[0], AllInvalid)
    )
    assert (
        ctx.value.errors[0].path == ['q'] and ctx.value.errors[1].path == ['q2']
    ) or (ctx.value.errors[1].path == ['q'] and ctx.value.errors[0].path == ['q2'])


def test_match_error_has_path():
    """https://github.com/alecthomas/voluptuous/issues/347"""
    s = Schema(
        {
            Required('q2'): Match("a"),
        }
    )
    with pytest.raises(MultipleInvalid) as ctx:
        s({'q2': 12})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], MatchInvalid)
    assert ctx.value.errors[0].path == ['q2']


def test_path_with_string():
    """Most common dict use with strings as keys"""
    s = Schema({'string_key': int})

    with pytest.raises(MultipleInvalid) as ctx:
        s({'string_key': 'str'})
    assert ctx.value.errors[0].path == ['string_key']


def test_path_with_list_index():
    """Position of the offending list index included in path as int"""
    s = Schema({'string_key': [int]})

    with pytest.raises(MultipleInvalid) as ctx:
        s({'string_key': [123, 'should be int']})
    assert ctx.value.errors[0].path == ['string_key', 1]


def test_path_with_tuple_index():
    """Position of the offending tuple index included in path as int"""
    s = Schema({'string_key': (int,)})

    with pytest.raises(MultipleInvalid) as ctx:
        s({'string_key': (123, 'should be int')})
    assert ctx.value.errors[0].path == ['string_key', 1]


def test_path_with_integer_dict_key():
    """Not obvious case with dict having not strings, but integers as keys"""
    s = Schema({1337: int})

    with pytest.raises(MultipleInvalid) as ctx:
        s({1337: 'should be int'})
    assert ctx.value.errors[0].path == [1337]


def test_path_with_float_dict_key():
    """Not obvious case with dict having not strings, but floats as keys"""
    s = Schema({13.37: int})

    with pytest.raises(MultipleInvalid) as ctx:
        s({13.37: 'should be int'})
    assert ctx.value.errors[0].path == [13.37]


def test_path_with_tuple_dict_key():
    """Not obvious case with dict having not strings, but tuples as keys"""
    s = Schema({('fancy', 'key'): int})

    with pytest.raises(MultipleInvalid) as ctx:
        s({('fancy', 'key'): 'should be int'})
    assert ctx.value.errors[0].path == [('fancy', 'key')]


def test_path_with_arbitrary_hashable_dict_key():
    """Not obvious case with dict having not strings, but arbitrary hashable objects as keys"""

    class HashableObjectWhichWillBeKeyInDict:
        def __hash__(self):
            return 1337  # dummy hash, used only for illustration

    s = Schema({HashableObjectWhichWillBeKeyInDict: [int]})

    hashable_obj_provided_in_input = HashableObjectWhichWillBeKeyInDict()

    with pytest.raises(MultipleInvalid) as ctx:
        s({hashable_obj_provided_in_input: [0, 1, 'should be int']})
    assert ctx.value.errors[0].path == [hashable_obj_provided_in_input, 2]


def test_self_any():
    schema = Schema({"number": int, "follow": Any(Self, "stop")})
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"number": "abc"})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], TypeInvalid)

    with raises(MultipleInvalid):
        schema({"follow": {"number": '123456.712'}})

    schema({"follow": {"number": 123456}})
    schema({"follow": {"follow": {"number": 123456}}})
    schema({"follow": {"follow": {"number": 123456, "follow": "stop"}}})


def test_self_all():
    schema = Schema(
        {
            "number": int,
            "follow": All(Self, Schema({"extra_number": int}, extra=ALLOW_EXTRA)),
        },
        extra=ALLOW_EXTRA,
    )
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"number": "abc"})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], TypeInvalid)

    with pytest.raises(MultipleInvalid) as ctx:
        schema({"follow": {"number": '123456.712'}})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], TypeInvalid)

    schema({"follow": {"number": 123456}})
    schema({"follow": {"follow": {"number": 123456}}})
    schema({"follow": {"number": 123456, "extra_number": 123}})

    with pytest.raises(MultipleInvalid) as ctx:
        schema({"follow": {"number": 123456, "extra_number": "123"}})
    assert len(ctx.value.errors) == 1
    assert isinstance(ctx.value.errors[0], TypeInvalid)


def test_SomeOf_on_bounds_assertion():
    with raises(
        AssertionError,
        'when using "SomeOf" you should specify at least one of min_valid and max_valid',
    ):
        SomeOf(validators=[])


def test_comparing_voluptuous_object_to_str():
    assert Optional('Classification') < 'Name'


def test_set_of_integers():
    schema = Schema({int})
    with raises(Invalid, 'expected a set'):
        schema(42)
    with raises(Invalid, 'expected a set'):
        schema(frozenset([42]))

    schema(set())
    schema(set([42]))
    schema(set([42, 43, 44]))
    with pytest.raises(MultipleInvalid, match="invalid value in set") as ctx:
        schema(set(['abc']))
    assert len(ctx.value.errors) == 1


def test_frozenset_of_integers():
    schema = Schema(frozenset([int]))
    with raises(Invalid, 'expected a frozenset'):
        schema(42)
    with raises(Invalid, 'expected a frozenset'):
        schema(set([42]))

    schema(frozenset())
    schema(frozenset([42]))
    schema(frozenset([42, 43, 44]))

    with pytest.raises(MultipleInvalid, match="invalid value in frozenset") as ctx:
        schema(frozenset(['abc']))
    assert len(ctx.value.errors) == 1


def test_set_of_integers_and_strings():
    schema = Schema({int, str})
    with raises(Invalid, 'expected a set'):
        schema(42)

    schema(set())
    schema(set([42]))
    schema(set(['abc']))
    schema(set([42, 'abc']))

    with pytest.raises(MultipleInvalid, match="invalid value in set") as ctx:
        schema(set([None]))
    assert len(ctx.value.errors) == 1


def test_frozenset_of_integers_and_strings():
    schema = Schema(frozenset([int, str]))
    with raises(Invalid, 'expected a frozenset'):
        schema(42)

    schema(frozenset())
    schema(frozenset([42]))
    schema(frozenset(['abc']))
    schema(frozenset([42, 'abc']))

    with pytest.raises(MultipleInvalid, match="invalid value in frozenset") as ctx:
        schema(frozenset([None]))
    assert len(ctx.value.errors) == 1


def test_coerce_in_set_is_applied():
    # A validator that transforms its input (e.g. Coerce) must have its result
    # reflected in the returned set, mirroring list/dict schemas. Previously the
    # returned set kept the original, un-coerced values. See issue #400.
    assert Schema({Coerce(int)})({'1', '2'}) == {1, 2}

    result = Schema(frozenset([Coerce(int)]))(frozenset({'1', '2'}))
    assert result == frozenset({1, 2})
    assert isinstance(result, frozenset)

    # Non-transforming validators still round-trip unchanged.
    assert Schema({int})({1, 2}) == {1, 2}


def test_lower_util_handles_various_inputs():
    assert Lower(3) == "3"
    assert Lower(u"3") == u"3"
    assert Lower(b'\xe2\x98\x83'.decode("UTF-8")) == b'\xe2\x98\x83'.decode("UTF-8")
    assert Lower(u"A") == u"a"


def test_upper_util_handles_various_inputs():
    assert Upper(3) == "3"
    assert Upper(u"3") == u"3"
    assert Upper(b'\xe2\x98\x83'.decode("UTF-8")) == b'\xe2\x98\x83'.decode("UTF-8")
    assert Upper(u"a") == u"A"


def test_capitalize_util_handles_various_inputs():
    assert Capitalize(3) == "3"
    assert Capitalize(u"3") == u"3"
    assert Capitalize(b'\xe2\x98\x83'.decode("UTF-8")) == b'\xe2\x98\x83'.decode(
        "UTF-8"
    )
    assert Capitalize(u"aaa aaa") == u"Aaa aaa"


def test_title_util_handles_various_inputs():
    assert Title(3) == "3"
    assert Title(u"3") == u"3"
    assert Title(b'\xe2\x98\x83'.decode("UTF-8")) == b'\xe2\x98\x83'.decode("UTF-8")
    assert Title(u"aaa aaa") == u"Aaa Aaa"


def test_strip_util_handles_various_inputs():
    assert Strip(3) == "3"
    assert Strip(u"3") == u"3"
    assert Strip(b'\xe2\x98\x83'.decode("UTF-8")) == b'\xe2\x98\x83'.decode("UTF-8")
    assert Strip(u" aaa ") == u"aaa"


def test_any_required():
    schema = Schema(Any({'a': int}, {'b': str}, required=True))

    with raises(MultipleInvalid, "required key not provided @ data['a']"):
        schema({})


def test_any_required_with_subschema():
    schema = Schema(
        Any({'a': Any(float, int)}, {'b': int}, {'c': {'aa': int}}, required=True)
    )

    with raises(MultipleInvalid, "required key not provided @ data['a']"):
        schema({})


def test_inclusive():
    schema = Schema(
        {
            Inclusive('x', 'stuff'): int,
            Inclusive('y', 'stuff'): int,
        }
    )

    r = schema({})
    assert r == {}

    r = schema({'x': 1, 'y': 2})
    assert r == {'x': 1, 'y': 2}

    with raises(
        MultipleInvalid,
        "some but not all values in the same group of inclusion 'stuff' @ data[<stuff>]",
    ):
        schema({'x': 1})


def test_inclusive_defaults():
    schema = Schema(
        {
            Inclusive('x', 'stuff', default=3): int,
            Inclusive('y', 'stuff', default=4): int,
        }
    )

    r = schema({})
    assert r == {'x': 3, 'y': 4}

    with raises(
        MultipleInvalid,
        "some but not all values in the same group of inclusion 'stuff' @ data[<stuff>]",
    ):
        r = schema({'x': 1})


def test_exclusive():
    schema = Schema(
        {
            Exclusive('x', 'stuff'): int,
            Exclusive('y', 'stuff'): int,
        }
    )

    r = schema({})
    assert r == {}

    r = schema({'x': 1})
    assert r == {'x': 1}

    with raises(
        MultipleInvalid,
        "two or more values in the same group of exclusion 'stuff' @ data[<stuff>]",
    ):
        r = schema({'x': 1, 'y': 2})


def test_any_with_discriminant():
    schema = Schema(
        {
            'implementation': Union(
                {
                    'type': 'A',
                    'a-value': str,
                },
                {
                    'type': 'B',
                    'b-value': int,
                },
                {
                    'type': 'C',
                    'c-value': bool,
                },
                discriminant=lambda value, alternatives: filter(
                    lambda v: v['type'] == value['type'], alternatives
                ),
            )
        }
    )
    with raises(
        MultipleInvalid,
        "expected bool for dictionary value @ data['implementation']['c-value']",
    ):
        schema({'implementation': {'type': 'C', 'c-value': None}})


def test_key1():
    def as_int(a):
        return int(a)

    schema = Schema({as_int: str})
    with pytest.raises(MultipleInvalid) as ctx:
        schema(
            {
                '1': 'one',
                'two': '2',
                '3': 'three',
                'four': '4',
            }
        )

    assert len(ctx.value.errors) == 2
    assert str(ctx.value.errors[0]) == "not a valid value @ data['two']"
    assert str(ctx.value.errors[1]) == "not a valid value @ data['four']"


def test_key2():
    def as_int(a):
        try:
            return int(a)
        except ValueError:
            raise Invalid('expecting a number')

    schema = Schema({as_int: str})
    with pytest.raises(MultipleInvalid) as ctx:
        schema(
            {
                '1': 'one',
                'two': '2',
                '3': 'three',
                'four': '4',
            }
        )
    assert len(ctx.value.errors) == 2
    assert str(ctx.value.errors[0]) == "expecting a number @ data['two']"
    assert str(ctx.value.errors[1]) == "expecting a number @ data['four']"


def test_any_with_extra_allow():
    schema = Schema(
        {
            Any("name", "area"): str,
            "domain": str,
        },
        extra=ALLOW_EXTRA,
    )

    result = schema(
        {
            "name": "one",
            "domain": "two",
            "additional_key": "extra",
        }
    )

    assert result == {
        "name": "one",
        "domain": "two",
        "additional_key": "extra",
    }


def test_any_with_extra_remove():
    schema = Schema(
        {
            Any("name", "area"): str,
            "domain": str,
        },
        extra=REMOVE_EXTRA,
    )

    result = schema(
        {
            "name": "one",
            "domain": "two",
            "additional_key": "extra",
        }
    )

    assert result == {
        "name": "one",
        "domain": "two",
    }


def test_any_with_extra_prevent():
    schema = Schema(
        {
            Any("name", "area"): str,
            "domain": str,
        },
        extra=PREVENT_EXTRA,
    )

    with pytest.raises(MultipleInvalid) as ctx:
        schema(
            {
                "name": "one",
                "domain": "two",
                "additional_key": "extra",
            }
        )

    assert len(ctx.value.errors) == 1
    assert str(ctx.value.errors[0]) == "not a valid value @ data['additional_key']"


def test_any_with_extra_none():
    schema = Schema(
        {
            Any("name", "area"): str,
            "domain": str,
        },
    )

    with pytest.raises(MultipleInvalid) as ctx:
        schema(
            {
                "name": "one",
                "domain": "two",
                "additional_key": "extra",
            }
        )

    assert len(ctx.value.errors) == 1
    assert str(ctx.value.errors[0]) == "not a valid value @ data['additional_key']"


def test_coerce_enum():
    """Test Coerce Enum"""

    class Choice(Enum):
        Easy = 1
        Medium = 2
        Hard = 3

    class StringChoice(str, Enum):
        Easy = "easy"
        Medium = "medium"
        Hard = "hard"

    schema = Schema(Coerce(Choice))
    string_schema = Schema(Coerce(StringChoice))

    # Valid value
    assert schema(1) == Choice.Easy
    assert string_schema("easy") == StringChoice.Easy

    # Invalid value
    with raises(Invalid, "expected Choice or one of 1, 2, 3"):
        schema(4)

    with raises(Invalid, "expected StringChoice or one of 'easy', 'medium', 'hard'"):
        string_schema("hello")


def test_enum_as_schema():
    """Test enum members can be used as scalar schemas and mapping keys."""

    class Choice(Enum):
        Easy = 1
        Hard = 3

    class StringChoice(str, Enum):
        Easy = 'easy'
        Hard = 'hard'

    # As a scalar schema, an enum member is matched by equality.
    schema = Schema(Choice.Easy)
    assert schema(Choice.Easy) == Choice.Easy
    with raises(Invalid, 'not a valid value'):
        schema(Choice.Hard)

    # As a mapping key, including default handling for missing keys.
    dict_schema = Schema({Optional(StringChoice.Easy, default=True): bool})
    assert dict_schema({}) == {StringChoice.Easy: True}
    assert dict_schema({'easy': False}) == {'easy': False}


class MyValueClass(object):
    def __init__(self, value=None):
        self.value = value


def test_object():
    s = Schema(Object({'value': 1}), required=True)
    s(MyValueClass(value=1))
    pytest.raises(MultipleInvalid, s, MyValueClass(value=2))
    pytest.raises(MultipleInvalid, s, 345)


def test_exception():
    s = Schema(None)
    with pytest.raises(MultipleInvalid) as ctx:
        s(123)

    invalid_scalar_excp_repr = "ScalarInvalid('not a valid value')"
    assert repr(ctx.value) == f"MultipleInvalid([{invalid_scalar_excp_repr}])"
    assert str(ctx.value.msg) == "not a valid value"
    assert str(ctx.value.error_message) == "not a valid value"
    assert str(ctx.value.errors) == f"[{invalid_scalar_excp_repr}]"
    ctx.value.add("Test Error")
    assert str(ctx.value.errors) == f"[{invalid_scalar_excp_repr}, 'Test Error']"


# Additional tests for humanize.py module to improve coverage
def test_humanize_error_with_nested_getitem_keyerror():
    """Test _nested_getitem with KeyError (line 19-22)."""
    from voluptuous.humanize import _nested_getitem

    # Test KeyError handling
    data = {'a': {'b': 1}}
    path = ['a', 'c']  # 'c' doesn't exist in {'b': 1}
    result = _nested_getitem(data, path)
    assert result is None


def test_humanize_error_with_nested_getitem_indexerror():
    """Test _nested_getitem with IndexError (line 19-22)."""
    from voluptuous.humanize import _nested_getitem

    # Test IndexError handling
    data = {'a': [1, 2, 3]}
    path = ['a', 5]  # Index 5 doesn't exist in [1, 2, 3]
    result = _nested_getitem(data, path)
    assert result is None


def test_humanize_error_with_nested_getitem_typeerror():
    """Test _nested_getitem with TypeError (line 19-22)."""
    from voluptuous.humanize import _nested_getitem

    # Test TypeError handling - data is not subscriptable
    data = 42  # int is not subscriptable
    path = ['a']
    result = _nested_getitem(data, path)
    assert result is None


def test_humanize_error_with_long_error_message():
    """Test humanize_error with long error message that gets truncated (line 45)."""
    from voluptuous.humanize import MAX_VALIDATION_ERROR_ITEM_LENGTH, humanize_error

    # Create a very long string that will be truncated
    long_string = "x" * (MAX_VALIDATION_ERROR_ITEM_LENGTH + 10)
    data = {'a': long_string}
    schema = Schema({'a': int})

    with pytest.raises(MultipleInvalid) as ctx:
        schema(data)

    error_message = humanize_error(data, ctx.value, max_sub_error_length=50)
    assert "..." in error_message
    assert len(error_message.split("Got ")[1]) <= 53  # 50 + 3 for "..."


def test_validate_with_humanized_errors_success():
    """Test validate_with_humanized_errors with successful validation (line 54-57)."""
    from voluptuous.humanize import validate_with_humanized_errors

    schema = Schema({'a': int, 'b': str})
    data = {'a': 42, 'b': 'hello'}

    result = validate_with_humanized_errors(data, schema)
    assert result == data


def test_validate_with_humanized_errors_failure():
    """Test validate_with_humanized_errors with validation failure (line 54-57)."""
    from voluptuous.humanize import Error, validate_with_humanized_errors

    schema = Schema({'a': int, 'b': str})
    data = {'a': 'not an int', 'b': 123}

    with pytest.raises(Error) as ctx:
        validate_with_humanized_errors(data, schema)

    error_message = str(ctx.value)
    assert "expected int for dictionary value @ data['a']" in error_message
    assert "expected str for dictionary value @ data['b']" in error_message
    assert "Got 'not an int'" in error_message
    assert "Got 123" in error_message


def test_validate_with_humanized_errors_custom_max_length():
    """Test validate_with_humanized_errors with custom max_sub_error_length."""
    from voluptuous.humanize import Error, validate_with_humanized_errors

    schema = Schema({'a': int})
    data = {'a': 'not an int'}

    with pytest.raises(Error) as ctx:
        validate_with_humanized_errors(data, schema, max_sub_error_length=10)

    error_message = str(ctx.value)
    assert "..." in error_message  # Should be truncated


def test_humanize_error_with_multiple_invalid():
    """Test humanize_error with MultipleInvalid containing multiple errors."""
    from voluptuous.humanize import humanize_error

    schema = Schema({'a': int, 'b': str, 'c': [int]})
    data = {'a': 'not an int', 'b': 123, 'c': ['not an int']}

    with pytest.raises(MultipleInvalid) as ctx:
        schema(data)

    error_message = humanize_error(data, ctx.value)
    # Should contain all three error messages
    assert "expected int for dictionary value @ data['a']" in error_message
    assert "expected str for dictionary value @ data['b']" in error_message
    assert "expected int @ data['c'][0]" in error_message


def test_humanize_error_with_single_invalid():
    """Test humanize_error with single Invalid error."""
    from voluptuous.humanize import humanize_error

    schema = Schema({'a': int})
    data = {'a': 'not an int'}

    with pytest.raises(MultipleInvalid) as ctx:
        schema(data)

    error_message = humanize_error(data, ctx.value)
    assert "expected int for dictionary value @ data['a']" in error_message
    assert "Got 'not an int'" in error_message


def test_humanize_error_with_none_data():
    """Test humanize_error with None data."""
    from voluptuous.humanize import _nested_getitem, humanize_error

    # Test _nested_getitem with None data
    result = _nested_getitem(None, ['a'])
    assert result is None

    # Test humanize_error with None data
    schema = Schema({'a': int})
    data = None

    with pytest.raises(MultipleInvalid) as ctx:
        schema(data)

    error_message = humanize_error(data, ctx.value)
    assert "expected a dictionary" in error_message


def test_required_complex_key_any():
    """Test Required with Any validator for multiple possible keys"""
    schema = Schema(
        {Required(Any("color", "temperature", "brightness")): str, "device_id": str}
    )

    # Should pass - defines one of the required keys
    result = schema({"color": "red", "device_id": "light1"})
    assert result == {"color": "red", "device_id": "light1"}

    # Should pass - defines several of the required keys
    result = schema({"color": "blue", "brightness": "50%", "device_id": "light1"})
    assert result == {"color": "blue", "brightness": "50%", "device_id": "light1"}

    # Should fail - has none of the required keys
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"device_id": "light1"})

    error_msg = str(ctx.value)
    assert (
        "at least one of ['color', 'temperature', 'brightness'] is required"
        in error_msg
    )


def test_required_complex_key_custom_message():
    """Test Required with Any validator and custom error message"""
    schema = Schema(
        {
            Required(
                Any("color", "temperature", "brightness"),
                msg="Please specify a lighting attribute",
            ): str,
            "device_id": str,
        }
    )

    # Should pass
    schema({"color": "red", "device_id": "light1"})

    # Should fail with custom message
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"device_id": "light1"})

    error_msg = str(ctx.value)
    assert "Please specify a lighting attribute" in error_msg


def test_required_complex_key_mixed_types():
    """Test Required with Any validator containing mixed key types"""
    schema = Schema({Required(Any("string_key", 123, 45.6)): str, "other": int})

    # Should work with string key
    result = schema({"string_key": "value", "other": 1})
    assert result == {"string_key": "value", "other": 1}

    # Should work with int key
    result = schema({123: "value", "other": 1})
    assert result == {123: "value", "other": 1}

    # Should work with float key
    result = schema({45.6: "value", "other": 1})
    assert result == {45.6: "value", "other": 1}

    # Should fail with none present
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"other": 1})

    error_msg = str(ctx.value)
    assert "at least one of ['string_key', 123, 45.6] is required" in error_msg


def test_required_complex_key_multiple_complex_requirements():
    """Test multiple Required complex keys in same schema"""
    schema = Schema(
        {
            Required(Any("color", "hue")): str,
            Required(Any("brightness", "intensity")): str,
            "device": str,
        }
    )

    # Should pass with one from each group
    result = schema({"color": "red", "brightness": "high", "device": "light"})
    assert result == {"color": "red", "brightness": "high", "device": "light"}

    # Should fail if missing on any group
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"brightness": "high", "device": "light"})

    error_msg = str(ctx.value)
    assert "at least one of ['color', 'hue'] is required" in error_msg


def test_required_complex_key_value_validation():
    """Test that value validation still works with complex required keys"""
    schema = Schema({Required(Any("color", "temperature")): str, "device": str})

    # Should pass with valid string value
    result = schema({"color": "red", "device": "light"})
    assert result == {"color": "red", "device": "light"}

    # Should fail with invalid value type
    with pytest.raises(MultipleInvalid) as ctx:
        schema({"color": 123, "device": "light"})  # color should be str, not int

    error_msg = str(ctx.value)
    assert "expected str" in error_msg


def test_complex_required_keys_with_specific_value_validation():
    """Test complex required keys combined with specific value validation for brightness range."""
    schema = Schema(
        {
            Required(Any('color', 'temperature', 'brightness')): object,
            'brightness': All(
                Coerce(int), Range(min=0, max=100)
            ),  # Additional validation for brightness specifically
            'device_id': str,
        }
    )

    # Valid - color provided, no brightness validation needed
    result = schema({'color': 'red', 'device_id': 'light1'})
    assert result == {'color': 'red', 'device_id': 'light1'}

    # Invalid - brightness provided but out of range (255 > 100)
    # Should NOT get "required field missing" error, but should get range error
    with pytest.raises(MultipleInvalid) as exc_info:
        schema({'brightness': '255', 'device_id': 'light1'})

    # Verify it's a range error, not a missing required field error
    error_msg = str(exc_info.value)
    assert "required" not in error_msg.lower()  # No "required field missing" error
    assert "value must be at most 100" in error_msg  # Range validation error


def test_required_complex_key_non_literal_validators():
    """Test Required(Any(...)) with type, regex, coercion, and mixed validators."""
    # Type validators
    type_schema = Schema({Required(Any(int, str)): object})
    assert type_schema({'a': 1}) == {'a': 1}
    assert type_schema({1: 'x'}) == {1: 'x'}
    with pytest.raises(MultipleInvalid) as ctx:
        type_schema({})
    assert len(ctx.value.errors) == 1
    assert str(ctx.value) == (
        "required key not provided @ data[Any(<class 'int'>, <class 'str'>, msg=None)]"
    )

    # Regex validators, including when shadowed by a specific literal key
    regex_schema = Schema(
        {
            Required(Any(Match('^foo_'), Match('^bar_'))): object,
            'foo_special': All(Coerce(int), Range(min=0, max=100)),
        }
    )
    assert regex_schema({'foo_1': 'ok'}) == {'foo_1': 'ok'}
    assert regex_schema({'bar_2': 'ok'}) == {'bar_2': 'ok'}
    assert regex_schema({'foo_special': '50'}) == {'foo_special': 50}
    with pytest.raises(MultipleInvalid) as ctx:
        regex_schema({'foo_special': '255'})
    assert len(ctx.value.errors) == 1
    assert "value must be at most 100" in str(ctx.value)

    # Mixed type + literal validators
    mixed_schema = Schema({Required(Any(str, 'fallback')): int})
    assert mixed_schema({'custom': 1}) == {'custom': 1}
    assert mixed_schema({'fallback': 2}) == {'fallback': 2}
    with pytest.raises(MultipleInvalid) as ctx:
        mixed_schema({})
    assert len(ctx.value.errors) == 1
    assert "at least one of" not in str(ctx.value)
    assert "required key not provided" in str(ctx.value)

    # Coercing key validator inside Any()
    coerce_schema = Schema({Required(Any(Coerce(int), 'auto')): str})
    assert coerce_schema({'42': 'ok'}) == {42: 'ok'}
    assert coerce_schema({'auto': 'ok'}) == {'auto': 'ok'}


def test_required_complex_key_bytes_enum_and_nested_any():
    """Test Required(Any(...)) with bytes, Enum members, and nested Any()."""
    from enum import Enum

    class Color(Enum):
        RED = 'red'
        BLUE = 'blue'

    enum_schema = Schema({Required(Any(Color.RED, Color.BLUE)): int})
    assert enum_schema({Color.RED: 1}) == {Color.RED: 1}
    with pytest.raises(MultipleInvalid) as ctx:
        enum_schema({})
    assert len(ctx.value.errors) == 1
    assert f"at least one of {[Color.RED, Color.BLUE]} is required" in str(ctx.value)

    bytes_schema = Schema({Required(Any(b'a', b'b')): int})
    assert bytes_schema({b'a': 1}) == {b'a': 1}
    with pytest.raises(MultipleInvalid) as ctx:
        bytes_schema({})
    assert len(ctx.value.errors) == 1
    assert "at least one of [b'a', b'b'] is required" in str(ctx.value)

    nested_schema = Schema({Required(Any(Any('a', 'b'), 'c')): int})
    assert nested_schema({'a': 1}) == {'a': 1}
    with pytest.raises(MultipleInvalid) as ctx:
        nested_schema({})
    assert len(ctx.value.errors) == 1
    assert "at least one of ['a', 'b', 'c'] is required" in str(ctx.value)


def test_required_complex_key_no_duplicate_errors_and_declaration_order():
    """Missing Required(Any(...)) emits one error in schema-declaration order."""
    schema = Schema(
        {
            Required('first'): str,
            Required(Any('color', 'temperature')): str,
            Required('last'): str,
        }
    )

    with pytest.raises(MultipleInvalid) as ctx:
        schema({})

    assert len(ctx.value.errors) == 3
    assert [str(e) for e in ctx.value.errors] == [
        "required key not provided @ data['first']",
        "at least one of ['color', 'temperature'] is required @ data[Any('color', 'temperature', msg=None)]",
        "required key not provided @ data['last']",
    ]


def test_required_complex_key_removed_keys_do_not_satisfy():
    """Keys stripped by Remove() must not satisfy Required(Any(...))."""
    for remove_key in (Remove('a'), Remove(str)):
        schema = Schema({remove_key: None, Required(Any('a', 'b')): str})

        with pytest.raises(MultipleInvalid) as ctx:
            schema({'a': None})
        assert len(ctx.value.errors) == 1
        assert "at least one of ['a', 'b'] is required" in str(ctx.value)

        assert schema({'a': None, 'b': 'ok'}) == {'b': 'ok'}

    shadowed_schema = Schema(
        {
            Remove('a'): None,
            Required(Any('a', 'b')): str,
            'b': All(Coerce(int), Range(min=0, max=10)),
        }
    )
    with pytest.raises(MultipleInvalid) as ctx:
        shadowed_schema({'a': None})
    assert "at least one of ['a', 'b'] is required" in str(ctx.value)
    assert shadowed_schema({'a': None, 'b': '5'}) == {'b': 5}


def test_required_complex_key_discriminant_omits_static_candidates():
    """Any(..., discriminant=...) must not advertise unfiltered static candidates."""

    def only_a(v, alts):
        return [x for x in alts if x == 'a']

    schema = Schema({Required(Any('a', 'b', discriminant=only_a)): int})
    assert schema({'a': 1}) == {'a': 1}
    with pytest.raises(MultipleInvalid):
        schema({'b': 1})
    with pytest.raises(MultipleInvalid) as ctx:
        schema({})
    assert len(ctx.value.errors) == 1
    assert "at least one of" not in str(ctx.value)
    assert "required key not provided" in str(ctx.value)

    nested_schema = Schema(
        {Required(Any(Any('a', 'b', discriminant=only_a), 'c')): int}
    )
    with pytest.raises(MultipleInvalid) as ctx:
        nested_schema({})
    assert len(ctx.value.errors) == 1
    assert "at least one of" not in str(ctx.value)
    assert "required key not provided" in str(ctx.value)


@pytest.mark.parametrize('schema_factory', [DataclassSchema, create_dataclass_schema])
@pytest.mark.parametrize('field_kind', ['plain', 'default', 'factory'])
def test_dataclass_non_init_fields(schema_factory, field_kind):
    from dataclasses import dataclass, field

    calls = []

    def make_items():
        calls.append(True)
        return []

    if field_kind == 'plain':
        derived = field(init=False)
    elif field_kind == 'default':
        derived = field(init=False, default=12)
    else:
        derived = field(init=False, default_factory=make_items)

    @dataclass
    class Record:
        value: int
        computed: int = derived

        def __post_init__(self):
            if field_kind == 'plain':
                self.computed = self.value * 2

    validate = schema_factory(Record)
    first = validate({'value': 6})
    second = validate({'value': 7})
    assert first.value == 6
    if field_kind == 'factory':
        assert first.computed == []
        assert first.computed is not second.computed
        assert len(calls) == 2
    else:
        assert first.computed == 12
    with pytest.raises(MultipleInvalid):
        validate({'value': 'invalid'})


@pytest.mark.parametrize('schema_factory', [DataclassSchema, create_dataclass_schema])
@pytest.mark.parametrize('extra', [PREVENT_EXTRA, REMOVE_EXTRA, ALLOW_EXTRA])
def test_dataclass_non_init_input_extra_policy(schema_factory, extra):
    from dataclasses import dataclass, field

    @dataclass(frozen=True)
    class Record:
        value: int
        computed: int = field(init=False, default=12)

    validate = schema_factory(Record, extra=extra)
    data = {'value': 6, 'computed': 99}
    if extra == PREVENT_EXTRA:
        with pytest.raises(MultipleInvalid) as exc:
            validate(data)
        assert exc.value.path == ['computed']
    else:
        assert validate(data) == Record(6)
    assert data == {'value': 6, 'computed': 99}


@pytest.mark.parametrize('schema_factory', [DataclassSchema, create_dataclass_schema])
def test_dataclass_inherited_non_init_field(schema_factory):
    from dataclasses import dataclass, field

    @dataclass
    class Base:
        computed: int = field(init=False, default=12)

    @dataclass
    class Record(Base):
        value: int

    validate = schema_factory(Record, {'value': Range(min=1)})
    assert validate({'value': 6}) == Record(6)
    with pytest.raises(MultipleInvalid):
        validate({'value': 0})


@pytest.mark.parametrize('schema_factory', [DataclassSchema, create_dataclass_schema])
def test_dataclass_non_init_factory_not_called_for_invalid_input(schema_factory):
    from dataclasses import dataclass, field

    calls = []

    def make_items():
        calls.append(True)
        return []

    @dataclass
    class Record:
        value: int
        items: list = field(init=False, default_factory=make_items)

    validate = schema_factory(Record)
    assert calls == []
    with pytest.raises(MultipleInvalid):
        validate({'value': 'invalid'})
    assert calls == []
    assert validate({'value': 1}).items == []
    assert calls == [True]
