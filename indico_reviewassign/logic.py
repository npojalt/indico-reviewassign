# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""The assignment rules, kept free of request handling so they can be tested directly."""

from collections import defaultdict

from indico.core.db import db
from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.abstracts.operations import create_abstract_review, update_abstract_review
from indico.modules.events.tracks.models.tracks import Track
from indico.modules.logs.models.entries import EventLogRealm, LogKind
from indico.util.date_time import now_utc

from indico_reviewassign import _
from indico_reviewassign.models.assignments import (ACTIVE_STATES, Assignment, AssignmentState, ConflictDeclaration,
                                                    Recommendation, ReviewerPoolEntry, ReviewRecommendation)


#: How a recommendation is stored in core's review. Core only knows accept,
#: reject and the track/duplicate/merge actions, and has no neutral value;
#: Waitlist and Request Revisions are not negative, so they become `accept`,
#: and the comment prefix written by `submit_review` names the real one.
CORE_ACTION = {
    Recommendation.accept: AbstractAction.accept,
    Recommendation.waitlist: AbstractAction.accept,
    Recommendation.request_revisions: AbstractAction.accept,
    Recommendation.reject: AbstractAction.reject,
}


class AssignmentError(ValueError):
    """An assignment the rules do not allow."""


def is_conflicted(abstract, user):
    """Whether `user` must never review `abstract`.

    True for the submitter and for anyone matching one of its persons --
    author, co-author or speaker -- by account or by any of the user's email
    addresses, since persons are often entered by email alone. Also true for
    anyone who already declared a conflict on it.
    """
    if abstract.submitter == user:
        return True
    emails = {e.lower() for e in user.all_emails}
    for link in abstract.person_links:
        person = link.person
        if person.user == user or (person.email and person.email.lower() in emails):
            return True
    return (Assignment.query
            .filter_by(abstract_id=abstract.id, user_id=user.id, state=AssignmentState.declined_coi)
            .has_rows())


def is_open_for_review(abstract):
    """Reviewing stops once core has decided, withdrawn or deleted the abstract."""
    return not abstract.is_deleted and abstract.state == AbstractState.submitted


def pool_users(track):
    entries = ReviewerPoolEntry.query.filter_by(track_id=track.id).all()
    return sorted((e.user for e in entries if not e.user.is_deleted), key=lambda u: u.id)


def candidate_abstracts(track):
    """Abstracts still awaiting a decision in this track, in a stable order."""
    return (Abstract.query
            .filter(Abstract.event_id == track.event_id,
                    ~Abstract.is_deleted,
                    Abstract.state == AbstractState.submitted,
                    Abstract.reviewed_for_tracks.any(Track.id == track.id))
            .order_by(Abstract.friendly_id)
            .all())


def active_assignments(abstract, track):
    return (Assignment.query
            .filter(Assignment.abstract_id == abstract.id, Assignment.track_id == track.id,
                    Assignment.state.in_(ACTIVE_STATES))
            .order_by(Assignment.id)
            .all())


def _load_counts(event, track=None):
    """{user_id: number of active assignments}, in the event or only in `track`."""
    query = (db.session.query(Assignment.user_id, db.func.count())
             .filter(Assignment.event_id == event.id, Assignment.state.in_(ACTIVE_STATES)))
    if track is not None:
        query = query.filter(Assignment.track_id == track.id)
    return defaultdict(int, query.group_by(Assignment.user_id).all())


def reviewer_load(event, user):
    return _load_counts(event)[user.id]


def workload(event, users):
    """{user: (assigned, completed)} across the whole event."""
    rows = (db.session.query(Assignment.user_id, Assignment.state, db.func.count())
            .filter(Assignment.event_id == event.id, Assignment.state.in_(ACTIVE_STATES))
            .group_by(Assignment.user_id, Assignment.state)
            .all())
    counts = defaultdict(lambda: [0, 0])
    for user_id, state, count in rows:
        counts[user_id][0] += count
        if state == AssignmentState.completed:
            counts[user_id][1] += count
    return {user: tuple(counts[user.id]) for user in users}


def plan_auto_assign(track, per_abstract, cap=None):
    """Work out an even assignment without changing anything.

    Abstracts are taken in friendly-id order. Each gets reviewers until it has
    `per_abstract` active assignments, each time picking the eligible pool
    member with the lowest load in the event, then the lowest load in this
    track, then the lowest user id -- so the same state always gives the same
    plan. Anyone at `cap` is skipped. What cannot be filled is reported, never
    forced.

    :return: ``(pairs, shortfalls)`` -- a list of ``(abstract, user)`` to
             assign, and a list of ``(abstract, missing_count)``.
    """
    event = track.event
    pool = pool_users(track)
    load = _load_counts(event)
    track_load = _load_counts(event, track)
    pairs = []
    shortfalls = []
    for abstract in candidate_abstracts(track):
        have = {a.user_id for a in active_assignments(abstract, track)}
        missing = per_abstract - len(have)
        while missing > 0:
            candidates = [u for u in pool
                          if u.id not in have and (not cap or load[u.id] < cap) and not is_conflicted(abstract, u)]
            if not candidates:
                shortfalls.append((abstract, missing))
                break
            user = min(candidates, key=lambda u: (load[u.id], track_load[u.id], u.id))
            pairs.append((abstract, user))
            have.add(user.id)
            load[user.id] += 1
            track_load[user.id] += 1
            missing -= 1
    return pairs, shortfalls


def assign(abstract, track, user, assigned_by):
    """Assign one reviewer, enforcing the rules. Returns the new assignment.

    :raise AssignmentError: if the user is not in the track's pool, has a
                            conflict, is already assigned, or the abstract is
                            not under review in that track.
    """
    if abstract.state != AbstractState.submitted or track not in abstract.reviewed_for_tracks:
        raise AssignmentError(_('This abstract is not awaiting review in this track.'))
    if not ReviewerPoolEntry.query.filter_by(track_id=track.id, user_id=user.id).has_rows():
        raise AssignmentError(_('{name} is not in the reviewer pool of this track.').format(name=user.full_name))
    if is_conflicted(abstract, user):
        raise AssignmentError(_('{name} has a conflict of interest with abstract #{id}.')
                              .format(name=user.full_name, id=abstract.friendly_id))
    if any(a.user_id == user.id for a in active_assignments(abstract, track)):
        raise AssignmentError(_('{name} is already assigned to abstract #{id}.')
                              .format(name=user.full_name, id=abstract.friendly_id))
    assignment = Assignment(event_id=abstract.event_id, abstract=abstract, track=track, user=user,
                            assigned_by=assigned_by)
    db.session.add(assignment)
    db.session.flush()
    abstract.log(*_log_args(), f'Abstract {abstract.verbose_title} assigned for review', assigned_by,
                 data={'Track': track.title, 'Reviewer': user.full_name})
    return assignment


def apply_plan(pairs, track, assigned_by):
    """Carry out a plan from `plan_auto_assign`, re-checking every pair against the rules."""
    created = []
    for abstract, user in pairs:
        try:
            created.append(assign(abstract, track, user, assigned_by))
        except AssignmentError:
            continue
    return created


def remove_assignment(assignment, user):
    """Take an assignment away. A review already submitted stays in core."""
    assignment.state = AssignmentState.removed
    db.session.flush()
    assignment.abstract.log(*_log_args(), f'Review assignment removed from {assignment.abstract.verbose_title}',
                            user, data={'Track': assignment.track.title, 'Reviewer': assignment.user.full_name})


def declare_conflict(assignment, reason, comment=''):
    """Decline an assignment for a conflict of interest.

    The reason is stored for organisers and conveners only. The abstract log
    records that a conflict was declared but not why, because the log is
    readable by every abstract manager.
    """
    if assignment.state != AssignmentState.assigned:
        raise AssignmentError(_('Only an assignment that is still to be reviewed can be declined.'))
    if not is_open_for_review(assignment.abstract):
        raise AssignmentError(_('This abstract is no longer under review.'))
    assignment.state = AssignmentState.declined_coi
    db.session.add(ConflictDeclaration(assignment=assignment, reason=reason, comment=comment or ''))
    db.session.flush()
    assignment.abstract.log(*_log_args(), f'Conflict of interest declared on {assignment.abstract.verbose_title}',
                            assignment.user, data={'Track': assignment.track.title})


def needs_replacement(track, per_abstract):
    """Conflict declarations on abstracts that are still short of reviewers."""
    declined = (Assignment.query
                .filter_by(track_id=track.id, state=AssignmentState.declined_coi)
                .order_by(Assignment.id)
                .all())
    result = []
    for assignment in declined:
        abstract = assignment.abstract
        if abstract.is_deleted or abstract.state != AbstractState.submitted:
            continue
        if len(active_assignments(abstract, track)) < per_abstract:
            result.append(assignment)
    return result


def review_comment_for_core(recommendation, comment):
    """The comment stored on core's review: a line naming the recommendation, then the reviewer's text."""
    prefix = _('[Recommendation: {}]').format(recommendation.title)
    return f'{prefix}\n\n{comment}' if comment else prefix


def submit_review(assignment, recommendation, comment, questions_data):
    """Create or update the core review for an assignment, and complete it.

    :param questions_data: ``{'question_<id>': value}`` for every one of the
                           event's review questions.
    """
    if assignment.state not in ACTIVE_STATES or not is_open_for_review(assignment.abstract):
        raise AssignmentError(_('This assignment can no longer be reviewed.'))
    review_data = {'proposed_action': CORE_ACTION[recommendation],
                   'comment': review_comment_for_core(recommendation, comment)}
    if assignment.review is None:
        review = create_abstract_review(assignment.abstract, assignment.track, assignment.user, review_data,
                                        questions_data)
        assignment.review = review
    else:
        review = assignment.review
        update_abstract_review(review, review_data, questions_data)
    record = review.reviewassign_recommendation
    if record is None:
        record = ReviewRecommendation(review=review)
        db.session.add(record)
    record.recommendation = recommendation
    record.comment = comment or ''
    if assignment.state != AssignmentState.completed:
        assignment.state = AssignmentState.completed
        assignment.completed_dt = now_utc()
    db.session.flush()
    return review


def reviewer_numbers(abstract):
    """{user_id: n} -- "Reviewer n" for each assigned reviewer, by assignment order.

    Declined and removed assignments keep their number, so a label never moves
    from one person to another.
    """
    assignments = Assignment.query.filter_by(abstract_id=abstract.id).order_by(Assignment.id).all()
    numbers = {}
    for assignment in assignments:
        numbers.setdefault(assignment.user_id, len(numbers) + 1)
    return numbers


def recommendation_counts(abstract):
    """{Recommendation: count} over the abstract's plugin-made reviews."""
    counts = defaultdict(int)
    for review in abstract.reviews:
        record = review.reviewassign_recommendation
        if record is not None:
            counts[record.recommendation] += 1
    return dict(counts)


def _log_args():
    return EventLogRealm.reviewing, LogKind.change, 'Review assignment'
