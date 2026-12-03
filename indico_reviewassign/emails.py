# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""The two reviewer emails organisers can rewrite: the assignment email and the reminder.

Each is a subject and a body with ``{placeholders}``, using core's
placeholder machinery (the same as Indico's abstract notification
templates). An event that has not rewritten one gets the built-in text
below, translated into each reviewer's language; a rewritten one goes out
as written.
"""

from indico.core.plugins import url_for_plugin
from indico.util.placeholders import Placeholder, get_missing_placeholders, replace_placeholders

from indico_reviewassign import _


ASSIGNED = 'assigned'
REMINDER = 'reminder'

#: Placeholder context per email, as passed to `signals.core.get_placeholders`.
CONTEXTS = {ASSIGNED: 'reviewassign-assigned-email', REMINDER: 'reviewassign-reminder-email'}

#: Event setting holding each email's ``{'subject': ..., 'body': ...}``, or None for the built-in text.
SETTINGS = {ASSIGNED: 'assigned_email', REMINDER: 'reminder_email'}


def _default_assigned():
    return {
        'subject': _('Abstracts assigned to you for review: {event_title}'),
        'body': _('Dear {first_name},\n'
                  '\n'
                  'You have been asked to review these abstracts for "{event_title}":\n'
                  '\n'
                  '{abstract_list}\n'
                  '\n'
                  'Your review queue lists them, with a link to each one:\n'
                  '{queue_url}\n'
                  '\n'
                  'If you recognise an abstract as the work of someone you are close to -- a colleague at your '
                  'institution, a recent collaborator, a personal connection -- please use "Declare conflict of '
                  'interest" on its page rather than reviewing it.'),
    }


def _default_reminder():
    return {
        'subject': _('Reminder: your review of abstract #{abstract_id}'),
        'body': _('Dear {first_name},\n'
                  '\n'
                  'This is a reminder that your review of abstract #{abstract_id} "{abstract_title}" for '
                  '"{event_title}" is still outstanding.\n'
                  '\n'
                  'You can write it here:\n'
                  '{review_url}\n'
                  '\n'
                  'Your review queue lists everything assigned to you:\n'
                  '{queue_url}'),
    }


_DEFAULTS = {ASSIGNED: _default_assigned, REMINDER: _default_reminder}


def default_email(kind):
    """The built-in subject and body, in the current language."""
    return {k: str(v) for k, v in _DEFAULTS[kind]().items()}


def custom_email(event, kind):
    """The event's own text for `kind`, or None when it uses the built-in one."""
    from indico_reviewassign.plugin import ReviewAssignPlugin
    return ReviewAssignPlugin.event_settings.get(event, SETTINGS[kind]) or None


def normalize_email(kind, subject, body):
    """What to store for a submitted subject and body: None means the built-in text.

    An empty body, or the built-in text sent back unchanged, keeps the built-in
    one -- which, unlike a stored copy, follows each reviewer's language.
    """
    subject = (subject or '').strip()
    body = (body or '').replace('\r\n', '\n').strip()
    default = default_email(kind)
    if not body or (subject, body) == (default['subject'], default['body']):
        return None
    return {'subject': subject or default['subject'], 'body': body}


def missing_placeholders(kind, body):
    return get_missing_placeholders(CONTEXTS[kind], body)


def render_email(kind, **kwargs):
    """The subject and body for one recipient. Call with the recipient's locale forced.

    :param kwargs: what the placeholders read: always `user` and `event`, plus
                   `assignments` for the assignment email, `assignment` for the reminder
    """
    text = custom_email(kwargs['event'], kind) or default_email(kind)
    context = CONTEXTS[kind]
    return (replace_placeholders(context, text['subject'], escape_html=False, **kwargs).replace('\n', ' '),
            replace_placeholders(context, text['body'], escape_html=False, **kwargs))


# --- placeholders ----------------------------------------------------------------------------------------------
# Both emails are rendered with `user` (the reviewer) and `event`; the
# assignment email adds `assignments`, the reminder `assignment`.


class FirstNamePlaceholder(Placeholder):
    name = 'first_name'
    description = _("The reviewer's first name")

    @classmethod
    def render(cls, user, **kwargs):
        return user.first_name


class LastNamePlaceholder(Placeholder):
    name = 'last_name'
    description = _("The reviewer's last name")

    @classmethod
    def render(cls, user, **kwargs):
        return user.last_name


class EventTitlePlaceholder(Placeholder):
    name = 'event_title'
    description = _('The title of the event')

    @classmethod
    def render(cls, event, **kwargs):
        return event.title


class QueueURLPlaceholder(Placeholder):
    name = 'queue_url'
    description = _("The link to the reviewer's review queue")

    @classmethod
    def render(cls, event, **kwargs):
        return url_for_plugin('reviewassign.queue', event, _external=True)


class AbstractListPlaceholder(Placeholder):
    name = 'abstract_list'
    description = _('The abstracts assigned, one per line: number, title and track')

    @classmethod
    def render(cls, assignments, **kwargs):
        return '\n'.join(f'  #{a.abstract.friendly_id} {a.abstract.title} ({a.track.title})'
                         for a in sorted(assignments, key=lambda a: a.abstract.friendly_id))


class AbstractCountPlaceholder(Placeholder):
    name = 'abstract_count'
    description = _('How many abstracts were assigned')

    @classmethod
    def render(cls, assignments, **kwargs):
        return str(len(assignments))


class AbstractIDPlaceholder(Placeholder):
    name = 'abstract_id'
    description = _('The number of the abstract')

    @classmethod
    def render(cls, assignment, **kwargs):
        return str(assignment.abstract.friendly_id)


class AbstractTitlePlaceholder(Placeholder):
    name = 'abstract_title'
    description = _('The title of the abstract')

    @classmethod
    def render(cls, assignment, **kwargs):
        return assignment.abstract.title


class TrackPlaceholder(Placeholder):
    name = 'track'
    description = _('The track the review is for')

    @classmethod
    def render(cls, assignment, **kwargs):
        return assignment.track.title


class ReviewURLPlaceholder(Placeholder):
    name = 'review_url'
    description = _('The link to the review page')

    @classmethod
    def render(cls, assignment, **kwargs):
        return url_for_plugin('reviewassign.review', assignment.event, assignment_id=assignment.id, _external=True)


class RequiredQueueURLPlaceholder(QueueURLPlaceholder):
    required = True


class RequiredReviewURLPlaceholder(ReviewURLPlaceholder):
    required = True


_COMMON = (FirstNamePlaceholder, LastNamePlaceholder, EventTitlePlaceholder)
PLACEHOLDERS = {
    ASSIGNED: (*_COMMON, AbstractListPlaceholder, AbstractCountPlaceholder, RequiredQueueURLPlaceholder),
    REMINDER: (*_COMMON, AbstractIDPlaceholder, AbstractTitlePlaceholder, TrackPlaceholder,
               RequiredReviewURLPlaceholder, QueueURLPlaceholder),
}
