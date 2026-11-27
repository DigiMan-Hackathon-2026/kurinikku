"""광고 시술 분야 판별 (TRD 8장 광고 분야 판별). 광고에서 읽은 글을 피부과·성형외과 중 하나로 나눈다."""

DERMATOLOGY = "피부과"
PLASTIC_SURGERY = "성형외과"

# 일본어·영어·한국어 광고 표현. 둘 다 나오면 더 많이 나온 쪽, 같으면 판별하지 않는다.
KEYWORDS = {
    PLASTIC_SURGERY: [
        "形成外科", "美容外科", "整形", "二重", "埋没", "切開", "鼻", "豊胸", "脂肪吸引", "輪郭",
        "plastic surgery", "rhinoplasty", "double eyelid", "liposuction",
        "성형", "쌍꺼풀", "코성형", "지방흡입", "윤곽",
    ],
    DERMATOLOGY: [
        "皮膚科", "美容皮膚科", "レーザー", "ボトックス", "ヒアルロン酸", "シミ", "ニキビ", "ピコ", "ハイフ", "ダーマ", "肌",
        "dermatology", "laser", "botox", "filler", "acne",
        "피부과", "레이저", "보톡스", "필러", "여드름", "기미", "울쎄라",
    ],
}


def ad_field(treatment: str | None, ad_text: str = "") -> str | None:
    text = f"{treatment or ''} {ad_text}".lower()
    hits = {field: sum(text.count(k.lower()) for k in words) for field, words in KEYWORDS.items()}
    plastic, derm = hits[PLASTIC_SURGERY], hits[DERMATOLOGY]
    if plastic == derm:
        return None
    return PLASTIC_SURGERY if plastic > derm else DERMATOLOGY
