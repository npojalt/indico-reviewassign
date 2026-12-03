# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest

from indico.core.plugins import url_for_plugin
from indico.modules.events.abstracts.models.abstracts import Abstract
from indico.modules.events.tracks.models.tracks import Track

from indico_reviewassign import emails
from indico_reviewassign.logic import assign
from indico_reviewassign.models.assignments import ReviewerPoolEntry
from indico_reviewassign.plugin import ReviewAssignPlugin


pytestmark = pytest.mark.usefixtures('request_context')


@pytest.fixture
def assignment(db, dummy_event, dummy_user, create_user):
    track = Track(event=dummy_event, title='Pedagogy')
    abstract = Abstract(event=dummy_event, title='Shadowing in class', friendly_id=7, submitter=dummy_user)
    abstract.submitted_for_tracks = abstract.reviewed_for_tracks = {track}
    reviewer = create_user(150, first_name='Ruth', last_name='Reviewer', email='ruth@example.com')
    db.session.add_all([track, abstract, ReviewerPoolEntry(event=dummy_event, track=track, user=reviewer)])
    db.session.flush()
    return assign(abstract, track, reviewer, dummy_user)


@pytest.fixture
def sent(monkeypatch):
    mails = []
    monkeypatch.setattr('indico_reviewassign.notifications.send_email', lambda email, *a, **kw: mails.append(email))
    return mails


def test_built_in_reminder_is_used_until_the_event_has_its_own(assignment, sent):
    from indico_reviewassign.notifications import notify_reminder

    notify_reminder(assignment)
    assert sent[-1]['subject'] == 'Reminder: your review of abstract #7'
    assert sent[-1]['body'].startswith('Dear Ruth,')
    assert '"Shadowing in class"' in sent[-1]['body']
    assert url_for_plugin('reviewassign.review', assignment.event, assignment_id=assignment.id,
                          _external=True) in sent[-1]['body']


def test_custom_reminder_fills_in_placeholders(assignment, sent):
    from indico_reviewassign.notifications import notify_reminder

    ReviewAssignPlugin.event_settings.set(assignment.event, 'reminder_email', {
        'subject': 'Due Friday: #{abstract_id}',
        'body': 'Hi {first_name} {last_name}, please review "{abstract_title}" ({track}) by Friday: {review_url}',
    })
    notify_reminder(assignment)
    assert sent[-1]['subject'] == 'Due Friday: #7'
    body = sent[-1]['body']
    assert body.startswith('Hi Ruth Reviewer, please review "Shadowing in class" (Pedagogy) by Friday: http')
    assert '{' not in body


def test_custom_assignment_email_lists_the_batch(assignment, sent):
    from indico_reviewassign.notifications import notify_assigned

    ReviewAssignPlugin.event_settings.set(assignment.event, 'assigned_email', {
        'subject': '{abstract_count} for {event_title}',
        'body': 'Deadline 1 March.\n{abstract_list}\n{queue_url}',
    })
    notify_assigned([assignment])
    assert sent[-1]['subject'] == f'1 for {assignment.event.title}'
    assert '  #7 Shadowing in class (Pedagogy)' in sent[-1]['body']
    assert assignment.last_notified_dt is not None


def test_html_is_not_escaped_in_plain_text_emails(assignment, sent):
    from indico_reviewassign.notifications import notify_reminder

    assignment.abstract.title = 'Q&A <in> class'
    notify_reminder(assignment)
    assert '"Q&A <in> class"' in sent[-1]['body']


def test_unchanged_or_empty_text_keeps_the_built_in_one():
    default = emails.default_email(emails.REMINDER)
    assert emails.normalize_email(emails.REMINDER, default['subject'], default['body']) is None
    # Browsers send CRLF line ends back from a textarea.
    assert emails.normalize_email(emails.REMINDER, default['subject'], default['body'].replace('\n', '\r\n')) is None
    assert emails.normalize_email(emails.REMINDER, 'Anything', '') is None
    assert emails.normalize_email(emails.REMINDER, '', 'Due {review_url}') == {
        'subject': default['subject'], 'body': 'Due {review_url}'}


def test_the_link_placeholders_are_required():
    assert emails.missing_placeholders(emails.REMINDER, 'Please review it.') == {'{review_url}'}
    assert emails.missing_placeholders(emails.REMINDER, 'Here: {review_url}') == set()
    assert emails.missing_placeholders(emails.ASSIGNED, 'You have work.') == {'{queue_url}'}
    for kind in (emails.ASSIGNED, emails.REMINDER):
        assert emails.missing_placeholders(kind, emails.default_email(kind)['body']) == set()
