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
    __titles__ = [None, _('To review'), _('Reviewed'), _('Declined (conflict of interest)'), _('Removed')]
    assigned = 1
    completed = 2
    declined_coi = 3
    removed = 4


#: The states in which an assignment counts towards a reviewer's workload and
#: towards an abstract's target number of reviews.
ACTIVE_STATES = (AssignmentState.assigned, AssignmentState.completed)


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

    event = db.relationship('Event', lazy=True)
    abstract = db.relationship('Abstract', lazy=True)
    track = db.relationship('Track', lazy=True)
    user = db.relationship('User', lazy=True, foreign_keys=user_id)
    assigned_by = db.relationship('User', lazy=True, foreign_keys=assigned_by_id)
    review = db.relationship('AbstractReview', lazy=True)

    @property
    def is_active(self):
        return self.state in ACTIVE_STATES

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
                             backref=db.backref('reviewassign_recommendation', uselist=False, lazy=True))

    def __repr__(self):
        return format_repr(self, 'review_id', recommendation=None)
