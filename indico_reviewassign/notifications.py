# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from collections import defaultdict

from indico.core.notifications import make_email, send_email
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


def notify_replacement_needed(assignment):
    """Tell the track's conveners a reviewer stepped back. Deliberately without the reason."""
    recipients = {u.email for u in track_conveners(assignment.track)}
    if not recipients:
        return
    tpl = get_template_module('reviewassign:emails/replacement_needed.txt', event=assignment.event,
                              assignment=assignment)
    send_email(make_email(bcc_list=recipients, template=tpl), assignment.event, 'Review assignment')
