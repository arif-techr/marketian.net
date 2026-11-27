from django import template

register = template.Library()


@register.filter
def initials(name):
    """The one or two letters in the circle at the top right: "Jane Doe" → JD, "jane@example.com" → J."""
    words = str(name or "").split("@")[0].replace(".", " ").replace("_", " ").split()
    letters = [word[0] for word in words if word[0].isalnum()]
    if not letters:
        return "?"
    return (letters[0] + (letters[-1] if len(letters) > 1 else "")).upper()
