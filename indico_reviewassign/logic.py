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
from indico.modules.events.abstracts.models.review_questions import AbstractReviewQuestion
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.abstracts.operations import create_abstract_review, update_abstract_review
from indico.modules.events.tracks.models.tracks import Track
from indico.modules.logs.models.entries import EventLogRealm, LogKind
from indico.util.date_time import now_utc

from indico_reviewassign import _
from indico_reviewassign.models.assignments import (ACTIVE_STATES, VACATED_STATES, Assignment, AssignmentState,
                                                    BlindReport, BlindReportState, ConflictDeclaration, ExcludedReview,
                                                    Recommendation, ReviewerPoolEntry, ReviewRecommendation,
                                                    UpdateReason)


#: How a recommendation is stored in core's review. Core only knows accept,
#: reject and the track/duplicate/merge actions, and has no neutral value;
#: Waitlist and Request Revisions are not negative, so they become `accept`.
#: Two yes/no questions on core's own review form (`recommendation_questions`)
#: and the comment prefix written by `submit_review` record the real one, so
#: that it survives in core even without this plugin.
CORE_ACTION = {
    Recommendation.accept: AbstractAction.accept,
    Recommendation.waitlist: AbstractAction.accept,
    Recommendation.request_revisions: AbstractAction.accept,
    Recommendation.reject: AbstractAction.reject,
}


#: The yes/no core review questions that carry a recommendation core cannot
#: hold: (event setting holding the question id, title, recommendation).
RECOMMENDATION_QUESTIONS = (
    ('waitlist_question_id', _('Reviewer recommends: waitlist / reserve'), Recommendation.waitlist),
    ('revisions_question_id', _('Reviewer recommends: revisions before acceptance'),
     Recommendation.request_revisions),
)

#: Custom field visibility to reviewers, as stored in the `field_visibility` event setting.
FIELD_ALWAYS = 'always'
FIELD_NOT_DOUBLE = 'not_double'
FIELD_NEVER = 'never'


class AssignmentError(ValueError):
    """An assignment the rules do not allow."""


def _settings():
    from indico_reviewassign.plugin import ReviewAssignPlugin
    return ReviewAssignPlugin.event_settings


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
    # Someone who stepped aside because the abstract gave its authors away,
    # or whose review was set aside for it, knows who wrote it.
    return (Assignment.query
            .filter(Assignment.abstract_id == abstract.id, Assignment.user_id == user.id,
                    Assignment.state.in_(VACATED_STATES))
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


def _counts_as_load():
    """What counts as work given to a reviewer: every review they wrote, and
    every review still to write on an abstract that is still open.

    An unfinished assignment on an abstract since withdrawn, decided or
    deleted is no work at all, and must not make its reviewer look busy.
    """
    return db.or_(Assignment.state == AssignmentState.completed,
                  db.and_(Assignment.state == AssignmentState.assigned,
                          Abstract.state == AbstractState.submitted, ~Abstract.is_deleted))


def _load_counts(event, track=None):
    """{user_id: workload}, in the event or only in `track`."""
    query = (db.session.query(Assignment.user_id, db.func.count())
             .join(Abstract, Abstract.id == Assignment.abstract_id)
             .filter(Assignment.event_id == event.id, _counts_as_load()))
    if track is not None:
        query = query.filter(Assignment.track_id == track.id)
    return defaultdict(int, query.group_by(Assignment.user_id).all())


def reviewer_load(event, user):
    return _load_counts(event)[user.id]


def workload(event, users):
    """{user: (assigned, completed)} across the whole event."""
    rows = (db.session.query(Assignment.user_id, Assignment.state, db.func.count())
            .join(Abstract, Abstract.id == Assignment.abstract_id)
            .filter(Assignment.event_id == event.id, _counts_as_load())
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
    """Reviewers who left abstracts that are still short of reviewers: a
    declared conflict, stepping aside, or a review excluded from judging.
    """
    declined = (Assignment.query
                .filter(Assignment.track_id == track.id, Assignment.state.in_(VACATED_STATES))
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


def can_edit_review(assignment):
    """Whether the reviewer may write or change their review now.

    A first review always; afterwards only if reviews are not locked once
    submitted, or the conveners (or a revision) have opened it again.
    """
    if assignment.state not in ACTIVE_STATES or not is_open_for_review(assignment.abstract):
        return False
    if assignment.review is None or assignment.update_requested_dt is not None:
        return True
    return not _settings().get(assignment.event, 'lock_after_submit')


def submit_review(assignment, recommendation, comment, questions_data, contrib_type=None):
    """Create or update the core review for an assignment, and complete it.

    :param questions_data: ``{'question_<id>': value}`` for the event's rubric
                           questions; the recommendation questions are filled
                           in here.
    :param contrib_type: the contribution type the reviewer proposes, kept
                         only for recommendations core stores as accept.
    """
    if not can_edit_review(assignment):
        raise AssignmentError(_('This review can no longer be changed.'))
    event = assignment.event
    questions_data = dict(questions_data)
    for question, rec in recommendation_questions(event, create=True):
        questions_data[f'question_{question.id}'] = recommendation == rec
    for question in event.abstract_review_questions:
        questions_data.setdefault(f'question_{question.id}', None)
    action = CORE_ACTION[recommendation]
    review_data = {'proposed_action': action,
                   'comment': review_comment_for_core(recommendation, comment),
                   'proposed_contribution_type': contrib_type if action == AbstractAction.accept else None}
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
    assignment.saved_dt = now_utc()
    assignment.update_requested_dt = None
    assignment.update_reason = None
    assignment.update_note = ''
    db.session.flush()
    return review


def request_update(assignment, user, note='', reason=UpdateReason.convener):
    """Open a submitted review again for its reviewer to update."""
    if assignment.state != AssignmentState.completed or not is_open_for_review(assignment.abstract):
        raise AssignmentError(_('Only a submitted review on an abstract still under review can be reopened.'))
    assignment.update_requested_dt = now_utc()
    # A convener's request does not make a review written before a revision
    # current again.
    if assignment.update_reason != UpdateReason.revision:
        assignment.update_reason = reason
    assignment.update_note = note or ''
    db.session.flush()
    what = 'Re-review after revision requested' if reason == UpdateReason.revision else 'Review update requested'
    assignment.abstract.log(*_log_args(), f'{what} on {assignment.abstract.verbose_title}', user,
                            data={'Track': assignment.track.title, 'Reviewer': assignment.user.full_name})
    return assignment


def on_revision(abstract, user):
    """The authors revised the abstract: every review already written now predates it.

    :return: the assignments reopened, for the caller to tell their reviewers.
    """
    if not is_open_for_review(abstract):
        return []
    reopened = []
    for assignment in (Assignment.query
                       .filter_by(abstract_id=abstract.id, state=AssignmentState.completed)
                       .order_by(Assignment.id)):
        request_update(assignment, user, reason=UpdateReason.revision)
        reopened.append(assignment)
    return reopened


def outstanding_assignments(abstract):
    """Reviewers who still owe a review on an open abstract: never written, or reopened."""
    if not is_open_for_review(abstract):
        return []
    return [a for a in (Assignment.query
                        .filter(Assignment.abstract_id == abstract.id, Assignment.state.in_(ACTIVE_STATES))
                        .order_by(Assignment.id))
            if a.state == AssignmentState.assigned or a.update_requested_dt is not None]


def review_status(abstract):
    """How far reviewing has got on an abstract, and its score from the reviews that count.

    A review written before the authors' latest revision is not counted,
    unless the organisers chose to count those too.
    """
    event = abstract.event
    per_abstract = _settings().get(event, 'reviews_per_abstract')
    count_stale = _settings().get(event, 'count_pre_revision_scores')
    assignments = (Assignment.query
                   .filter(Assignment.abstract_id == abstract.id, Assignment.state.in_(ACTIVE_STATES))
                   .all())
    stale_reviews = {a.review_id for a in assignments if a.is_pre_revision}
    done = sum(1 for a in assignments if a.state == AssignmentState.completed and not a.is_pre_revision)
    scores = [r.score for r in abstract.reviews
              if r.score is not None and (count_stale or r.id not in stale_reviews)]
    target = per_abstract * max(1, len(abstract.reviewed_for_tracks))
    return {
        'score': sum(scores) / len(scores) if scores else None,
        'pre_revision': len(stale_reviews),
        'counts_pre_revision': bool(count_stale),
        'done': done,
        'target': target,
        'outstanding': len(outstanding_assignments(abstract)),
        'ready': done >= target and not stale_reviews,
    }


def recommendation_questions(event, create=False):
    """The yes/no core questions recording Waitlist and Request revisions, as ``[(question, recommendation)]``.

    Made the first time they are needed. One the organisers deleted is not
    brought back.
    """
    settings = _settings()
    result = []
    for setting, title, rec in RECOMMENDATION_QUESTIONS:
        question_id = settings.get(event, setting)
        question = AbstractReviewQuestion.get(question_id) if question_id else None
        if question is None and question_id is None and create:
            question = AbstractReviewQuestion(
                event_id=event.id, field_type='bool', title=str(title), is_required=False,
                description=str(_('Filled in by Review assignment from the recommendation the reviewer chose. '
                                  'Not scored.')))
            db.session.add(question)
            db.session.flush()
            settings.set(event, setting, question.id)
        if question is not None and not question.is_deleted and question.event_id == event.id:
            result.append((question, rec))
    return result


def rubric_questions(event):
    """The event's review questions a reviewer answers: all but the recommendation ones."""
    own = {q.id for q, _rec in recommendation_questions(event)}
    return [q for q in event.abstract_review_questions if q.id not in own]


def field_visibility(event, field):
    return _settings().get(event, 'field_visibility').get(str(field.id), FIELD_NOT_DOUBLE)


def visible_field_values(abstract, blind_mode):
    """Custom field answers a reviewer may see.

    Active fields not restricted to managers, and of those only the ones the
    organisers allow in the current blind mode. In double-blind a field
    nobody has decided about stays hidden: a field such as "Institution"
    would give the authors away.
    """
    from indico.modules.events.contributions.models.fields import ContributionFieldVisibility
    result = []
    for fv in abstract.field_values:
        field = fv.contribution_field
        if not field.is_active or field.visibility == ContributionFieldVisibility.managers_only:
            continue
        rule = field_visibility(abstract.event, field)
        if rule == FIELD_NEVER or (rule == FIELD_NOT_DOUBLE and blind_mode == 'double'):
            continue
        result.append(fv)
    return result


def report_blind(assignment, location, comment='', field=None, step_aside=False):
    """Record that a double-blind abstract identifies its authors.

    The reviewer may carry on, or -- if they have not reviewed it yet --
    step aside, which asks the conveners for a replacement.
    """
    if assignment.state not in ACTIVE_STATES or not is_open_for_review(assignment.abstract):
        raise AssignmentError(_('This abstract is no longer under review.'))
    if step_aside and assignment.state != AssignmentState.assigned:
        raise AssignmentError(_('You have already reviewed this abstract; report it without stepping aside.'))
    report = BlindReport(abstract=assignment.abstract, assignment=assignment, location=location, field=field,
                         comment=comment or '', stepped_aside=step_aside)
    db.session.add(report)
    if step_aside:
        assignment.state = AssignmentState.stepped_aside
    db.session.flush()
    assignment.abstract.log(*_log_args(), f'Identifying information reported on '
                                          f'{assignment.abstract.verbose_title}', assignment.user,
                            data={'Track': assignment.track.title, 'Where': str(report.where),
                                  'Reviewer stepped aside': step_aside})
    return report


def open_blind_reports(track):
    return (BlindReport.query
            .join(Assignment, Assignment.id == BlindReport.assignment_id)
            .join(Abstract, Abstract.id == BlindReport.abstract_id)
            .filter(Assignment.track_id == track.id, BlindReport.state == BlindReportState.open,
                    Abstract.state == AbstractState.submitted, ~Abstract.is_deleted)
            .order_by(BlindReport.created_dt, BlindReport.id)
            .all())


def resolve_blind_report(report, user, state):
    report.state = state
    report.resolved_by = user
    report.resolved_dt = now_utc()
    db.session.flush()


def exclude_review(assignment, user, reason=''):
    """Take a submitted review out of judging.

    Core has no way to set a review aside -- it averages them all -- so its
    copy is deleted. The plugin keeps what the reviewer wrote, and the
    conveners are asked for a replacement reviewer.
    """
    review = assignment.review
    if assignment.state != AssignmentState.completed or review is None:
        raise AssignmentError(_('Only a submitted review can be excluded.'))
    if not is_open_for_review(assignment.abstract):
        raise AssignmentError(_('This abstract is no longer under review.'))
    record = review.reviewassign_recommendation
    rubric = set(rubric_questions(assignment.event))
    ratings = [[r.question.title, str(r.question.field.get_friendly_value(r.value))]
               for r in sorted(review.ratings, key=lambda r: r.question.position) if r.question in rubric]
    db.session.add(ExcludedReview(assignment=assignment, recommendation=record.recommendation if record else None,
                                  comment=record.comment if record else review.comment, ratings=ratings,
                                  score=review.score, reviewed_dt=review.modified_dt or review.created_dt,
                                  excluded_by=user, reason=reason or ''))
    assignment.review = None
    assignment.state = AssignmentState.excluded
    assignment.update_requested_dt = None
    assignment.update_reason = None
    db.session.flush()
    abstract = review.abstract
    abstract.reviews.remove(review)
    db.session.flush()
    abstract.log(*_log_args(), f'Review excluded from judging on {abstract.verbose_title}', user,
                 data={'Track': assignment.track.title, 'Reviewer': assignment.user.full_name,
                       'Reason': reason or ''})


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
