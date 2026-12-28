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

    # Explicit negative phrases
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

    # Explicit positive phrases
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

    # Check negative responses first.
    # This prevents "not required" from being interpreted
    # as a positive response because it contains "required".

    for phrase in no_phrases:

        if normalized == phrase or normalized.startswith(
            phrase + " "
        ) or normalized.startswith(phrase + ","):

            return "no"

    # Check positive responses.

    for phrase in yes_phrases:

        if normalized == phrase or normalized.startswith(
            phrase + " "
        ) or normalized.startswith(phrase + ","):

            return "yes"

    # Handle direct statements such as:
    # "Authentication is required."
    positive_patterns = [
        r"\bis required\b",
        r"\bwe require\b",
        r"\bwe need\b",
        r"\bwe want\b",
        r"\bmust be included\b",
        r"\bshould be included\b",
        r"\bplease add\b"
    ]

    for pattern in positive_patterns:

        if re.search(pattern, normalized):
            return "yes"

    # Handle direct rejection statements.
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
        r"\bwe do not want\b"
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
    document = get_brief(request.brief_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Project brief not found."
        )

    # 3. Remove MongoDB internal ID
    brief_data = {
        key: value
        for key, value in document.items()
        if key != "_id"
    }

    try:
        brief = ProjectBrief.model_validate(brief_data)

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Stored project brief has an invalid structure."
        )

    # 4. Find clarification question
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

    # 5. Find linked requirement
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

    # 6. Interpret the LATEST client answer
    interpretation = interpret_client_answer(answer_text)

    # 7. Update question.
    # Previous answers are replaced with the latest answer.
    # Repeated submissions are intentionally allowed.

    question.answered = True
    question.answer_text = answer_text

    # 8. Update requirement status

    if interpretation == "yes":

        requirement.status = "confirmed"
        requirement.evidence = None

        requirement.reason = (
            "Client explicitly confirmed this requirement. "
            f"Latest client response: {answer_text}"
        )

    elif interpretation == "no":

        requirement.status = "rejected"
        requirement.evidence = None

        requirement.reason = (
            "Client explicitly rejected this requirement. "
            f"Latest client response: {answer_text}"
        )

    else:

        requirement.status = "needs_confirmation"
        requirement.evidence = None

        requirement.reason = (
            "Client provided an answer, but its meaning "
            "is not sufficiently clear to confirm or reject "
            "the requirement. Further clarification is needed. "
            f"Latest client response: {answer_text}"
        )

    # 9. Save updated brief in MongoDB

    updated_data = brief.model_dump()

    success = update_brief(
        request.brief_id,
        updated_data
    )

    if not success:

        raise HTTPException(
            status_code=500,
            detail="Failed to update project brief."
        )

    # 10. Return updated requirement

    status_message = {
        "yes": "Requirement confirmed successfully.",
        "no": "Requirement rejected successfully.",
        "unclear": "Answer saved. Further clarification is required."
    }

    return AnswerResponse(
        message=status_message[interpretation],
        updated_requirement=requirement
    )