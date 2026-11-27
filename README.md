# clinic

DigiMan「찍으면 안심」의 클리닉 모듈입니다. 클리닉 광고 사진을 받아 글자를 인식하고, `ml`로 공식 명단과 매칭한 뒤, 3분기 판정을 거쳐 클리닉 카드 내용(`ClinicResult`)을 돌려줍니다.

- 의존: `ml`만 씁니다. LINE과 drug는 모릅니다.
- 설계: DigiMan 해커톤 TRD 7장, `clinic_impl_plan.md`

```bash
uv sync
uv run pytest
```
