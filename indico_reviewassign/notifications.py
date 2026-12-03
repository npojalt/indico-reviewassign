# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from collections import defaultdict

from indico.core.notifications import make_email, send_email
from indico.util.date_time import now_utc
from indico.util.i18n import force_locale
from indico.web.flask.templating import get_template_module

from indico_reviewassign.emails import ASSIGNED, REMINDER, render_email
from indico_reviewassign.util import track_conveners


def _user_locale(user):
    return user.settings.get('lang') if user else None


def _send_per_locale(recipients, render, event, module):
    """BCC one email per recipient language, each rendered in that language.

    Core sends notifications in the recipient's language, not the language of
    whoever clicked. A recipient without a language setting (or without an
    account) gets the server default.

    :param recipients: ``{email: locale or None}``
    :param render: called with the locale forced; returns the template module
    """
    by_locale = defaultdict(set)
    for email, locale in recipients.items():
        by_locale[locale].add(email)
    for locale, emails in by_locale.items():
        with force_locale(locale):
            email = make_email(bcc_list=emails, template=render())
        send_email(email, event, module)


def notify_assigned(assignments):
    """Email each reviewer once, listing everything a batch gave them."""
    by_user = defaultdict(list)
    for assignment in assignments:
        by_user[assignment.user].append(assignment)
    for user, items in by_user.items():
        event = items[0].event
        with user.force_user_locale():
            subject, body = render_email(ASSIGNED, user=user, event=event, assignments=items)
        send_email(make_email(to_list={user.email}, subject=subject, body=body), event, 'Review assignment')
        for assignment in items:
            assignment.last_notified_dt = now_utc()


def notify_replacement_needed(assignment):
    """Tell the track's conveners a reviewer stepped back. Deliberately without a conflict's reason."""
    recipients = {u.email: _user_locale(u) for u in track_conveners(assignment.track)}
    if not recipients:
        return
    _send_per_locale(recipients, lambda: get_template_module('reviewassign:emails/replacement_needed.txt',
                                                             event=assignment.event, assignment=assignment),
                     assignment.event, 'Review assignment')


def _to_reviewer(assignment, template, **kwargs):
    with assignment.user.force_user_locale():
        tpl = get_template_module(f'reviewassign:emails/{template}', event=assignment.event, assignment=assignment,
                                  **kwargs)
        email = make_email(to_list={assignment.user.email}, template=tpl)
    send_email(email, assignment.event, 'Review assignment')
    assignment.last_notified_dt = now_utc()


def notify_update_requested(assignment):
    """Ask a reviewer to look at their submitted review again -- for a convener, or after a revision."""
    _to_reviewer(assignment, 'update_requested.txt')


def notify_reminder(assignment):
    """Remind a reviewer of a review they still owe."""
    user, event = assignment.user, assignment.event
    with user.force_user_locale():
        subject, body = render_email(REMINDER, user=user, event=event, assignment=assignment)
    send_email(make_email(to_list={user.email}, subject=subject, body=body), event, 'Review assignment')
    assignment.last_notified_dt = now_utc()


def notify_blind_report(report):
    """Tell the track's conveners an abstract identifies its authors."""
    assignment = report.assignment
    recipients = {u.email: _user_locale(u) for u in track_conveners(assignment.track)}
    if not recipients:
        return
    _send_per_locale(recipients, lambda: get_template_module('reviewassign:emails/blind_report.txt',
                                                             event=assignment.event, report=report,
                                                             assignment=assignment),
                     assignment.event, 'Review assignment')
