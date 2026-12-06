from django import template

from core.display_names import display_name


register = template.Library()


@register.filter
def friendly_name(user):
    return display_name(user)
