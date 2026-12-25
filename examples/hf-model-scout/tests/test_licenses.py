import pytest

from hf_model_scout.licenses import classify, commercially_usable, extract_license


@pytest.mark.parametrize(
    "model,expected",
    [
        ({"cardData": {"license": "Apache-2.0"}}, "apache-2.0"),
        ({"cardData": {"license": ["mit", "apache-2.0"]}}, "mit"),
        ({"cardData": {"license": "other", "license_name": "OpenMDW-1.1"}}, "openmdw-1.1"),
        ({"cardData": {"license": "other"}, "tags": ["license:other"]}, "other"),
        ({"tags": ["transformers", "license:cc-by-nc-4.0"]}, "cc-by-nc-4.0"),
        ({"tags": ["transformers"]}, None),
    ],
)
def test_extract_license(model, expected):
    assert extract_license(model) == expected


@pytest.mark.parametrize(
    "lic,cls",
    [
        ("apache-2.0", "permissive"),
        ("mit", "permissive"),
        ("cc-by-4.0", "permissive"),
        ("llama3.1", "conditional"),
        ("gemma", "conditional"),
        ("creativeml-openrail-m", "conditional"),
        ("gpl-3.0", "conditional"),
        ("cc-by-nc-sa-4.0", "non_commercial"),
        ("cc-by-nc-4.0", "non_commercial"),
        ("other", "unknown"),
        (None, "unknown"),
        ("made-up-license", "unknown"),
    ],
)
def test_classify(lic, cls):
    assert classify(lic) == cls


def test_only_permissive_and_conditional_are_commercial():
    assert commercially_usable("permissive") and commercially_usable("conditional")
    assert not commercially_usable("non_commercial") and not commercially_usable("unknown")
