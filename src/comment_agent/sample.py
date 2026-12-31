"""The invented comments and drafts the program starts with, one for each case the page can show."""

from comment_agent.drafter import Draft, Kind
from comment_agent.fake_platform import SAMPLE_COMMENT
from comment_agent.video_platform import Comment

VIDEO = SAMPLE_COMMENT.video_title
FIRST = Comment("sample-2", "Another Viewer", "First!", VIDEO)
ORDER = Comment("sample-3", "Third Viewer", "Would you build one for me? I would pay you.", VIDEO)
PLANS = Comment("sample-4", "Fourth Viewer", "Where can I find the plans?", VIDEO)

SAMPLE_COMMENTS = (SAMPLE_COMMENT, FIRST, ORDER, PLANS)

SAMPLE_DRAFTS = {
    SAMPLE_COMMENT.text: Draft(Kind.REPLY, "Thank you! It took me about nine hours."),
    FIRST.text: Draft(Kind.SKIP),
    ORDER.text: Draft(Kind.FOR_OWNER),
    # Breaks a rule on purpose.
    PLANS.text: Draft(Kind.REPLY, "Here they are: https://example.com/plans"),
}
