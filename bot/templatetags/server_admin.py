
from django import template

register = template.Library()


@register.simple_tag
def server_filter_choices(cl, spec):
    return list(spec.choices(cl))
