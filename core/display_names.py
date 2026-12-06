import re


GENERATED_USERNAME = re.compile(r'^google_[0-9a-f]{32}$', re.IGNORECASE)


def email_prefix_name(email):
    prefix = (email or '').split('@', 1)[0]
    words = re.sub(r'[^\w]+', ' ', prefix, flags=re.UNICODE).strip()
    return words.title()[:150]


def display_name(user):
    if user.get_full_name().strip():
        return user.get_full_name().strip()
    if user.first_name.strip():
        return user.first_name.strip()
    if user.username and not GENERATED_USERNAME.fullmatch(user.username):
        return user.username
    return email_prefix_name(user.email) or 'Google user'
