"""Classify the requested output before considering its subject matter."""

import re

PATTERNS = (
    (
        "rewrite",
        r"rewrit|rephras|polish|proofread|tone of|translate|다듬|윤문|어조|말투|번역|다시 써",
    ),
    ("summary", r"summari[sz]|summary|condense|tl;?dr|요약|핵심만|간추"),
    (
        "extract",
        r"extract (?:the )?(?:fields?|names?|ids?|values?|dates?|emails?|rows?)|필드.*추출|추출해|뽑아",
    ),
    (
        "write",
        r"explain|describe|draft|blog|email|essay|write (?:an? )?(?:article|guide|report|post|explanation)|설명|초안|이메일|블로그|글을|글 써|소개문",
    ),
    ("docs", r"readme|documentation|document the|문서화|사용 설명서|매뉴얼"),
    ("visual", r"screenshot|mockup|layout|visual|\bui\b|이미지|스크린샷|화면|시각화|레이아웃"),
    (
        "hard",
        r"cross.service|race condition|distributed deadlock|subtle bug|서비스 간|경쟁 상태|분산 장애|교착",
    ),
    ("design", r"architect|system design|아키텍처|구조 설계|시스템 설계"),
    ("research", r"research|literature|compare sources|종합 조사|연구|문헌|심층 조사"),
    (
        "analysis",
        r"quantitative|statistics|regression(?![ -]tests?)|calculate|analy[sz]e (?:the )?(?:csv|data|metrics|sales)|math|수치|정량|통계|회귀(?!\s*테스트)|데이터 분석|분석해|계산|수학",
    ),
    ("test", r"\btests?\b|pytest|검증|테스트"),
    ("debug", r"debug|diagnos|bug|exception|crash|fix .*error|디버깅|오류|버그|예외|원인"),
    ("trivial", r"typo|rename|one.line|오타|한 줄|이름만"),
    ("search", r"look up|find |search|찾아|검색"),
    ("code", r"code|implement|patch|refactor|function|script|코드|수정|구현|함수|작성"),
)


def detect(text, explicit="auto"):
    if explicit != "auto":
        return explicit, "explicit task"
    t = " ".join(text.lower().split())
    # A request to build a summarizer or explain a bug has a different deliverable
    # from a request to summarize prose or fix the bug.
    if re.search(
        r"^(?:please )?(?:write|build|create|implement) (?:an? )?(?:python |js )?(?:function|script|program|tool|parser)|(?:스크립트|함수|코드|프로그램)(?:를|을)?\s*(?:작성|구현|만들|변경|수정)",
        t,
    ):
        return "code", "implementation requested"
    if re.search(r"^(?:please )?(?:explain|describe)\b|설명(?:해|하|하는 글|문)", t):
        return "write", "explanation requested"
    if re.search(r"rewrite (?:the )?(?:code|function|script)|코드.*리팩토링", t):
        return "code", "code change"
    # Tests accompanying a change are acceptance criteria. A request for
    # regression tests alone is testing, not statistical regression.
    if re.search(r"테스트|검증|\btests?\b|pytest", t):
        if re.search(r"구현(?:하|해|할|과|\s|$)|리팩[터토]링|\b(?:implement|refactor)\b", t):
            return "code", "implementation with tests"
        if re.search(r"(?:버그|오류|결함|예외).*(?:수정|고치|고쳐)|\bfix\b.*\b(?:bug|error)\b", t):
            return "debug", "fix with tests"
        if re.search(r"회귀\s*테스트|regression[ -]tests?", t):
            return "test", "regression tests requested"
    if re.search(r"코드\s*(?:리뷰|검토)|(?:review (?:the )?code|code review)", t):
        return "code", "code review"
    if re.search(r"^(?:please )?(?:implement|refactor|patch)\b|구현(?:하|해|할|\s|$)|리팩[터토]링", t):
        return "code", "implementation requested"
    for kind, pattern in PATTERNS[:3]:
        if re.search(pattern, t):
            return kind, "requested deliverable"
    narrow_edit = re.search(
        r"오타(?:만|를)?\s*(?:수정|고치|고쳐)|이름만\s*(?:변경|바꿔)|\bfix (?:a |the )?typos?\b|\btypos? only\b",
        t,
    )
    if narrow_edit and not re.search(r"그리고|동시에|추가로|(?:수정|변경)하고|\band\b|[;\n]", t):
        return "trivial", "narrow edit requested"
    if (re.search(r"\b(?:regression analysis|statistical tests?)\b|통계\s*검정", t)
            or (re.search(r"\b(?:variance|metrics?|mean|average)\b|평균|분산|지표", t)
                and re.search(r"\b(?:calculate|compute|estimate)\b|계산|산출", t))):
        return "analysis", "quantitative result requested"
    for kind, pattern in PATTERNS[4:7]:
        if re.search(pattern, t):
            return kind, "requested deliverable"
    if (re.search(r"전체\s*계획|종합\s*계획|로드맵|\b(?:overall plan|project[- ]wide plan|roadmap)\b", t)
            and re.search(r"수립|세우|세워|작성|만들|짜|초안|\b(?:plan|draft|create|develop|build)\b", t)
            and not re.search(r"\b(?:test|query) plan\b|테스트\s*계획|쿼리\s*계획", t)):
        return "coordinator", "project-wide plan requested"
    rl = re.search(r"강화\s*학습|\breinforcement learning\b|\b(?:rl|ppo|sac)\b", t)
    if (re.search(r"실험|\b(?:experiments?|ablation)\b|대조군", t)
            and (rl or re.search(r"연구|\bresearch\b", t))
            and re.search(r"설계|비교|계획|\b(?:design|compare|plan)\b", t)):
        return "research", "research experiment requested"
    if (re.search(r"방법론|\bmethodolog(?:y|ies)\b", t)
            and re.search(r"비교|\bcompar(?:e|ing)\b", t)):
        return "research", "research methodology comparison"
    if (rl and re.search(r"보상\s*함수|정책\s*(?:망|아키텍처)|상태\s*(?:/|와)\s*행동\s*공간|"
                         r"\breward functions?\b|\bpolicy (?:architecture|networks?)\b|\b(?:state|action) space\b", t)
            and re.search(r"설계|\bdesign\b", t)):
        return "design", "reinforcement learning policy design"
    for kind, pattern in PATTERNS:
        if re.search(pattern, t):
            return kind, "requested deliverable"
    return "coordinator", "ambiguous deliverable; plan first"
