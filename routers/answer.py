
from fastapi import APIRouter, HTTPException
import re

from schemas import (
    AnswerRequest,
    AnswerResponse,
    ProjectBrief
)

from database.database import get_brief, update_brief


router = APIRouter()


# --------------------------------
# INTERPRET CLIENT ANSWER
# --------------------------------

def interpret_client_answer(answer: str) -> str:
    """
    Interpret the client's latest answer.

    Returns:
        yes     -> Requirement confirmed.
        no      -> Requirement rejected.
        unclear -> More clarification required.
    """

    normalized = answer.strip().lower()
    normalized = re.sub(r"\s+", " ", normalized)

    if not normalized:
        return "unclear"

    # --------------------------------
    # 1. EXPLICIT NEGATIVE RESPONSES
    # --------------------------------

    no_phrases = [
        "not required",
        "not needed",
        "don't need",
        "do not need",
        "dont need",
        "don't want",
        "do not want",
        "dont want",
        "don't require",
        "do not require",
        "not necessary",
        "exclude it",
        "skip it",
        "we won't",
        "we will not",
        "no, we don't",
        "no, we do not",
        "no",
        "nope",
        "not at all"
    ]

    for phrase in no_phrases:

        if (
            normalized == phrase
            or normalized.startswith(phrase + " ")
            or normalized.startswith(phrase + ",")
        ):
            return "no"

    # --------------------------------
    # 2. EXPLICIT POSITIVE RESPONSES
    # --------------------------------

    yes_phrases = [
        "yes",
        "yeah",
        "yep",
        "sure",
        "correct",
        "absolutely",
        "definitely",
        "we do",
        "we want",
        "we need",
        "we require",
        "we would like",
        "please include",
        "include it",
        "it is required",
        "required",
        "go ahead",
        "must have",
        "should include",
        "support it",
        "implement it"
    ]

    for phrase in yes_phrases:

        if (
            normalized == phrase
            or normalized.startswith(phrase + " ")
            or normalized.startswith(phrase + ",")
        ):
            return "yes"

    # --------------------------------
    # 3. POSITIVE SELECTIONS / CHOICES
    # --------------------------------

    positive_patterns = [
        r"\bis required\b",
        r"\bwe require\b",
        r"\bwe need\b",
        r"\bwe want\b",
        r"\bmust be included\b",
        r"\bshould be included\b",
        r"\bplease add\b",
        r"\bplease use\b",
        r"\buse\s+\w+",
        r"\bintegrate\s+\w+",
        r"\bchoose\s+\w+",
        r"\bselect\s+\w+",
        r"\bgo with\s+\w+",
        r"\bimplement\s+\w+",
        r"\bwe prefer\s+\w+",
        r"\bwe have selected\s+\w+",
        r"\bwe will use\s+\w+"
    ]

    for pattern in positive_patterns:

        if re.search(pattern, normalized):
            return "yes"

    # --------------------------------
    # 4. NEGATIVE STATEMENTS
    # --------------------------------

    negative_patterns = [
        r"\bis not required\b",
        r"\bisn't required\b",
        r"\bis not needed\b",
        r"\bisn't needed\b",
        r"\bnot necessary\b",
        r"\bshould not be included\b",
        r"\bshouldn't be included\b",
        r"\bwe don't need\b",
        r"\bwe do not need\b",
        r"\bwe don't want\b",
        r"\bwe do not want\b",
        r"\bwe have decided not to\b",
        r"\bwe will not use\b",
        r"\bwe won't use\b"
    ]

    for pattern in negative_patterns:

        if re.search(pattern, normalized):
            return "no"

    return "unclear"


# --------------------------------
# ANSWER API
# --------------------------------

@router.post(
    "/answer",
    response_model=AnswerResponse
)
def answer_question(request: AnswerRequest):

    # 1. Validate answer
    answer_text = request.answer.strip()

    if not answer_text:
        raise HTTPException(
            status_code=422,
            detail="Answer cannot be empty."
        )

    # 2. Retrieve project brief
    try:
        document = get_brief(request.brief_id)

    except Exception as e:

        print("DATABASE RETRIEVAL ERROR:", repr(e))

        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve project brief."
        )

    if document is None:

        raise HTTPException(
            status_code=404,
            detail="Project brief not found."
        )

    # 3. Remove MongoDB internal ID
    brief_data = {
        key: value
        for key, value in document.items()
        if key not in ["_id", "created_at"]
    }

    # 4. Validate stored project brief
    try:

        brief = ProjectBrief.model_validate(brief_data)

    except Exception as e:

        print("BRIEF VALIDATION ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Stored project brief has an invalid structure."
        )

    # 5. Find clarification question
    question = next(
        (
            q for q in brief.questions
            if q.id == request.question_id
        ),
        None
    )

    if question is None:

        raise HTTPException(
            status_code=404,
            detail="Question not found."
        )

    # 6. Find linked requirement
    requirement = next(
        (
            r for r in brief.requirements
            if r.id == question.linked_requirement_id
        ),
        None
    )

    if requirement is None:

        raise HTTPException(
            status_code=500,
            detail="Linked requirement not found."
        )

    # 7. Interpret latest answer
    interpretation = interpret_client_answer(answer_text)

    # 8. Update question
    # Repeated answers are allowed.
    # Latest answer replaces the previous answer.

    question.answered = True
    question.answer_text = answer_text

    # 9. Update requirement status

    if interpretation == "yes":

        requirement.status = "confirmed"
        requirement.evidence = None

        requirement.reason = (
            "Client explicitly confirmed this requirement. "
            f"Latest client response: {answer_text}"
        )

        message = "Requirement confirmed successfully."

    elif interpretation == "no":

        requirement.status = "rejected"
        requirement.evidence = None

        requirement.reason = (
            "Client explicitly rejected this requirement. "
            f"Latest client response: {answer_text}"
        )

        message = "Requirement rejected successfully."

    else:

        requirement.status = "needs_confirmation"
        requirement.evidence = None

        requirement.reason = (
            "Client provided an answer, but its meaning "
            "is not sufficiently clear to confirm or reject "
            "the requirement. Further clarification is needed. "
            f"Latest client response: {answer_text}"
        )

        message = (
            "Answer saved. Further clarification is required."
        )

    # 10. Save updated brief in MongoDB

    updated_data = brief.model_dump()

    try:

        success = update_brief(
            request.brief_id,
            updated_data
        )

    except Exception as e:

        print("DATABASE UPDATE ERROR:", repr(e))

        raise HTTPException(
            status_code=503,
            detail="Unable to save the updated answer."
        )

    if not success:

        raise HTTPException(
            status_code=500,
            detail="Failed to update project brief."
        )

    # 11. Return updated requirement

    return AnswerResponse(
        message=message,
        updated_requirement=requirement
    )