"""Classify the requested output before considering its subject matter."""

import re

PATTERNS = (
    ("rewrite", r"rewrit|rephras|polish|proofread|tone of|translate|다듬|윤문|어조|말투|번역|다시 써"),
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
        r"quantitative|statistics|regression|calculate|analy[sz]e (?:the )?(?:csv|data|metrics|sales)|math|수치|정량|통계|회귀|데이터 분석|분석해|계산|수학",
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
    for kind, pattern in PATTERNS:
        if re.search(pattern, t):
            return kind, "requested deliverable"
    return "coordinator", "ambiguous deliverable; plan first"
