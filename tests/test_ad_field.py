import pytest

from clinic.ad_field import DERMATOLOGY, PLASTIC_SURGERY, ad_field


@pytest.mark.parametrize(
    ("treatment", "text", "field"),
    [
        ("二重整形", "", PLASTIC_SURGERY),
        ("ピコレーザー", "シミ取り", DERMATOLOGY),
        ("Botox", "", DERMATOLOGY),
        ("코성형", "", PLASTIC_SURGERY),
        (None, "美容皮膚科 ボトックス・ヒアルロン酸", DERMATOLOGY),
    ],
)
def test_maps_ad_wording_to_field(treatment, text, field):
    assert ad_field(treatment, text) == field


def test_no_keywords_is_undetermined():
    assert ad_field("健康診断", "") is None


def test_tie_is_undetermined():
    assert ad_field("形成外科", "皮膚科") is None
