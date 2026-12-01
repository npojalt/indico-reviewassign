# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.db import db
from indico.core.db.sqlalchemy import PyIntEnum, UTCDateTime
from indico.util.date_time import now_utc
from indico.util.enum import RichIntEnum
from indico.util.locators import locator_property
from indico.util.string import format_repr

from indico_reviewassign import _


class AssignmentState(RichIntEnum):
    __titles__ = [None, _('To review'), _('Reviewed'), _('Declined (conflict of interest)'), _('Removed'),
                  _('Stepped aside (identifying information)'), _('Excluded from judging')]
    assigned = 1
    completed = 2
    declined_coi = 3
    removed = 4
    stepped_aside = 5
    excluded = 6


#: The states in which an assignment counts towards a reviewer's workload and
#: towards an abstract's target number of reviews.
ACTIVE_STATES = (AssignmentState.assigned, AssignmentState.completed)

#: The states in which a reviewer has left an abstract that still needs
#: someone else: the conveners are asked for a replacement.
VACATED_STATES = (AssignmentState.declined_coi, AssignmentState.stepped_aside, AssignmentState.excluded)


class UpdateReason(RichIntEnum):
    __titles__ = [None, _('Update requested'), _('Re-review after revision')]
    convener = 1
    revision = 2


class BlindLocation(RichIntEnum):
    __titles__ = [None, _('Title'), _('Content'), _('An attachment'), _('A custom field'), _('Somewhere else')]
    title = 1
    content = 2
    attachment = 3
    custom_field = 4
    other = 5


class BlindReportState(RichIntEnum):
    __titles__ = [None, _('Open'), _('Dismissed'), _('Handled')]
    open = 1
    dismissed = 2
    handled = 3


class COIReason(RichIntEnum):
    __titles__ = [None, _('Same institution'), _('Recent collaborator'), _('Personal relationship'), _('Other')]
    same_institution = 1
    recent_collaborator = 2
    personal_relationship = 3
    other = 4


class Recommendation(RichIntEnum):
    __titles__ = [None, _('Accept (ready as-is)'), _('Waitlist / Reserve'), _('Request revisions'), _('Reject')]
    __css_classes__ = [None, 'success', 'highlight', 'warning', 'error']
    accept = 1
    waitlist = 2
    request_revisions = 3
    reject = 4


class ReviewerPoolEntry(db.Model):
    """A user eligible to be assigned abstracts in one track."""

    __tablename__ = 'pool_entries'
    __table_args__ = (db.UniqueConstraint('track_id', 'user_id'),
                      {'schema': 'plugin_reviewassign'})

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('events.events.id'), nullable=False, index=True)
    track_id = db.Column(db.Integer, db.ForeignKey('events.tracks.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=False, index=True)
    added_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)

    event = db.relationship('Event', lazy=True)
    track = db.relationship('Track', lazy=True)
    user = db.relationship('User', lazy=True)

    def __repr__(self):
        return format_repr(self, 'id', 'track_id', 'user_id')


class Assignment(db.Model):
    """One reviewer asked to review one abstract for one track."""

    __tablename__ = 'assignments'
    __table_args__ = (db.Index(None, 'abstract_id', 'track_id', 'user_id', unique=True,
                               postgresql_where=db.text(f'state IN ({AssignmentState.assigned.value}, '
                                                        f'{AssignmentState.completed.value})')),
                      {'schema': 'plugin_reviewassign'})

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('events.events.id'), nullable=False, index=True)
    abstract_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstracts.id'), nullable=False, index=True)
    track_id = db.Column(db.Integer, db.ForeignKey('events.tracks.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=False, index=True)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=True)
    assigned_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)
    state = db.Column(PyIntEnum(AssignmentState), nullable=False, default=AssignmentState.assigned)
    completed_dt = db.Column(UTCDateTime, nullable=True)
    #: The core review this assignment produced, once submitted.
    review_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstract_reviews.id'), nullable=True)
    #: When the reviewer last saved their review.
    saved_dt = db.Column(UTCDateTime, nullable=True)
    #: Set while a submitted review is open again for the reviewer to update:
    #: a convener asked, or the authors revised the abstract. Cleared when the
    #: reviewer saves.
    update_requested_dt = db.Column(UTCDateTime, nullable=True)
    update_reason = db.Column(PyIntEnum(UpdateReason), nullable=True)
    update_note = db.Column(db.Text, nullable=False, default='')
    #: When the reviewer was last emailed about this assignment.
    last_notified_dt = db.Column(UTCDateTime, nullable=True)

    event = db.relationship('Event', lazy=True)
    abstract = db.relationship('Abstract', lazy=True)
    track = db.relationship('Track', lazy=True)
    user = db.relationship('User', lazy=True, foreign_keys=user_id)
    assigned_by = db.relationship('User', lazy=True, foreign_keys=assigned_by_id)
    review = db.relationship('AbstractReview', lazy=True)

    @property
    def is_active(self):
        return self.state in ACTIVE_STATES

    @property
    def is_pre_revision(self):
        """A submitted review written before the authors' latest revision."""
        return (self.state == AssignmentState.completed and self.update_requested_dt is not None
                and self.update_reason == UpdateReason.revision)

    @locator_property
    def locator(self):
        return dict(self.event.locator, assignment_id=self.id)

    def __repr__(self):
        return format_repr(self, 'id', 'abstract_id', 'track_id', 'user_id', state=None)


class ConflictDeclaration(db.Model):
    """Why a reviewer declined an assignment. Only organisers and conveners may read it."""

    __tablename__ = 'conflicts'
    __table_args__ = {'schema': 'plugin_reviewassign'}

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('plugin_reviewassign.assignments.id'), nullable=False,
                              unique=True)
    reason = db.Column(PyIntEnum(COIReason), nullable=False)
    comment = db.Column(db.Text, nullable=False, default='')
    created_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)

    assignment = db.relationship('Assignment', lazy=True,
                                 backref=db.backref('conflict', uselist=False, lazy=True))

    def __repr__(self):
        return format_repr(self, 'id', 'assignment_id', reason=None)


class ReviewRecommendation(db.Model):
    """The four-way recommendation a reviewer gave, which core's review cannot hold.

    Also keeps the reviewer's own comment: the comment stored on the core
    review carries a prefix naming the recommendation, so that core's
    judgment screen tells the truth about it, and the reviewer editing their
    review must get back what they typed rather than that prefix.
    """

    __tablename__ = 'recommendations'
    __table_args__ = {'schema': 'plugin_reviewassign'}

    review_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstract_reviews.id'), primary_key=True)
    recommendation = db.Column(PyIntEnum(Recommendation), nullable=False)
    comment = db.Column(db.Text, nullable=False, default='')

    review = db.relationship('AbstractReview', lazy=True,
                             backref=db.backref('reviewassign_recommendation', uselist=False, lazy=True,
                                                cascade='all, delete-orphan'))

    def __repr__(self):
        return format_repr(self, 'review_id', recommendation=None)


class BlindReport(db.Model):
    """A reviewer's report that a double-blind abstract identifies its authors."""

    __tablename__ = 'blind_reports'
    __table_args__ = {'schema': 'plugin_reviewassign'}

    id = db.Column(db.Integer, primary_key=True)
    abstract_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstracts.id'), nullable=False, index=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('plugin_reviewassign.assignments.id'), nullable=False,
                              index=True)
    location = db.Column(PyIntEnum(BlindLocation), nullable=False)
    #: The custom field, when `location` is one.
    field_id = db.Column(db.Integer, db.ForeignKey('events.contribution_fields.id'), nullable=True)
    comment = db.Column(db.Text, nullable=False, default='')
    #: Whether the reviewer stepped aside rather than carrying on.
    stepped_aside = db.Column(db.Boolean, nullable=False, default=False)
    created_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)
    state = db.Column(PyIntEnum(BlindReportState), nullable=False, default=BlindReportState.open)
    resolved_by_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=True)
    resolved_dt = db.Column(UTCDateTime, nullable=True)

    abstract = db.relationship('Abstract', lazy=True)
    assignment = db.relationship('Assignment', lazy=True, backref=db.backref('blind_reports', lazy=True))
    field = db.relationship('ContributionField', lazy=True)
    resolved_by = db.relationship('User', lazy=True)

    @property
    def where(self):
        if self.location == BlindLocation.custom_field and self.field:
            return self.field.title
        return self.location.title

    def __repr__(self):
        return format_repr(self, 'id', 'abstract_id', 'assignment_id', location=None, state=None)


class ExcludedReview(db.Model):
    """A copy of a review taken out of judging.

    Core averages every review of an abstract into its score and has no way
    to set one aside, so excluding a review deletes core's copy. This keeps
    what the reviewer wrote, for the record.
    """

    __tablename__ = 'excluded_reviews'
    __table_args__ = {'schema': 'plugin_reviewassign'}

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('plugin_reviewassign.assignments.id'), nullable=False,
                              unique=True)
    recommendation = db.Column(PyIntEnum(Recommendation), nullable=True)
    comment = db.Column(db.Text, nullable=False, default='')
    #: ``[[question title, answer as shown], ...]`` in question order.
    ratings = db.Column(db.JSON, nullable=False, default=list)
    score = db.Column(db.Float, nullable=True)
    reviewed_dt = db.Column(UTCDateTime, nullable=True)
    excluded_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)
    excluded_by_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=True)
    reason = db.Column(db.Text, nullable=False, default='')

    assignment = db.relationship('Assignment', lazy=True,
                                 backref=db.backref('excluded_review', uselist=False, lazy=True))
    excluded_by = db.relationship('User', lazy=True)

    def __repr__(self):
        return format_repr(self, 'id', 'assignment_id')
