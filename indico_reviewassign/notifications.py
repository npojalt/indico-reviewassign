# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from collections import defaultdict

from indico.core.notifications import make_email, send_email
from indico.util.date_time import now_utc
from indico.web.flask.templating import get_template_module

from indico_reviewassign.util import track_conveners


def notify_assigned(assignments):
    """Email each reviewer once, listing everything a batch gave them."""
    by_user = defaultdict(list)
    for assignment in assignments:
        by_user[assignment.user].append(assignment)
    for user, items in by_user.items():
        event = items[0].event
        tpl = get_template_module('reviewassign:emails/assigned.txt', event=event, user=user,
                                  assignments=sorted(items, key=lambda a: a.abstract.friendly_id))
        send_email(make_email(to_list={user.email}, template=tpl), event, 'Review assignment')
        for assignment in items:
            assignment.last_notified_dt = now_utc()


def notify_replacement_needed(assignment):
    """Tell the track's conveners a reviewer stepped back. Deliberately without a conflict's reason."""
    recipients = {u.email for u in track_conveners(assignment.track)}
    if not recipients:
        return
    tpl = get_template_module('reviewassign:emails/replacement_needed.txt', event=assignment.event,
                              assignment=assignment)
    send_email(make_email(bcc_list=recipients, template=tpl), assignment.event, 'Review assignment')


def _to_reviewer(assignment, template, **kwargs):
    tpl = get_template_module(f'reviewassign:emails/{template}', event=assignment.event, assignment=assignment,
                              **kwargs)
    send_email(make_email(to_list={assignment.user.email}, template=tpl), assignment.event, 'Review assignment')
    assignment.last_notified_dt = now_utc()


def notify_update_requested(assignment):
    """Ask a reviewer to look at their submitted review again -- for a convener, or after a revision."""
    _to_reviewer(assignment, 'update_requested.txt')


def notify_reminder(assignment):
    """Remind a reviewer of a review they still owe."""
    _to_reviewer(assignment, 'reminder.txt')


def notify_blind_report(report):
    """Tell the track's conveners an abstract identifies its authors."""
    assignment = report.assignment
    recipients = {u.email for u in track_conveners(assignment.track)}
    if not recipients:
        return
    tpl = get_template_module('reviewassign:emails/blind_report.txt', event=assignment.event, report=report,
                              assignment=assignment)
    send_email(make_email(bcc_list=recipients, template=tpl), assignment.event, 'Review assignment')
