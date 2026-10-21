# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from flask import session

from indico.core import signals
from indico.core.db import db
from indico.core.plugins import IndicoPlugin, url_for_plugin
from indico.modules.events.abstracts.models.review_questions import AbstractReviewQuestion
from indico.modules.events.features.base import EventFeature
from indico.modules.events.layout.util import MenuEntryData
from indico.web.menu import SideMenuItem

from indico_reviewassign import _, contract
from indico_reviewassign.blueprint import blueprint


#: The event feature this plugin is gated behind. Also used by `blueprint.py`.
FEATURE_NAME = 'reviewassign'

#: Blind modes, as stored in the `blind_mode` event setting.
BLIND_MODES = ('none', 'single', 'double')

#: The two rubric questions seeded into an event that has none yet, so that
#: topic value and readiness are scored apart from the start. Organisers edit
#: them in core's reviewing settings like any other question.
RUBRIC_QUESTIONS = (
    (_('Topic relevance & fit'), _('Is this a worthwhile subject for the conference?')),
    (_('Clarity & readiness'), _('Is the proposal ready to present as-is, or does it need coaching or refinement?')),
)


class ReviewAssignPlugin(IndicoPlugin):
    """Review Assignment

    Assigns individual abstracts to individual reviewers -- by hand or by an
    even, deterministic auto-assign -- blocks self-review, takes confidential
    conflict-of-interest declarations, and gives reviewers a queue of only
    their own abstracts, shown single- or double-blind.
    """

    configurable = False

    default_event_settings = {
        'blind_mode': 'double',
        'reviews_per_abstract': 2,
        'max_per_reviewer': 0,
        'show_peer_reviews': True,
        'notify_on_assign': True,
    }

    def init(self):
        super().init()
        self.connect(signals.event.get_feature_definitions, self._get_feature_definitions)
        self.connect(signals.menu.items, self._add_management_sidemenu_item, sender='event-management-sidemenu')
        self.connect(signals.event.sidemenu, self._add_display_sidemenu_items)
        self.connect(contract.assigned_reviewers, self._assigned_reviewers)
        self.connect(contract.reviewer_number, self._reviewer_number)
        self.connect(contract.blind_mode, self._blind_mode)
        self.connect(contract.recommendations, self._recommendations)

    def get_blueprints(self):
        return blueprint

    def _get_feature_definitions(self, sender, **kwargs):
        return ReviewAssignFeature

    def _add_management_sidemenu_item(self, sender, event, **kwargs):
        if not event.has_feature(FEATURE_NAME) or not event.can_manage(session.user, permission='abstracts'):
            return
        return SideMenuItem('reviewassign', _('Review assignment'), url_for_plugin('reviewassign.board', event),
                            section='workflows', weight=19)

    def _add_display_sidemenu_items(self, sender, **kwargs):
        from indico_reviewassign.access import can_use_board, has_assignments

        # `visible` rather than withholding the entry: an entry that stops being
        # returned is one core removes from the event's layout menu, losing any
        # position or title a manager gave it.
        yield MenuEntryData(title=_('Review assignment'), name='board', endpoint='reviewassign.board', position=8,
                            visible=lambda event: event.has_feature(FEATURE_NAME) and can_use_board(event,
                                                                                                    session.user))
        yield MenuEntryData(title=_('My review queue'), name='queue', endpoint='reviewassign.queue', position=8,
                            visible=lambda event: event.has_feature(FEATURE_NAME) and has_assignments(event,
                                                                                                      session.user))

    def _assigned_reviewers(self, abstract, **kwargs):
        if not abstract.event.has_feature(FEATURE_NAME):
            return None
        from indico_reviewassign.models.assignments import ACTIVE_STATES, Assignment
        return {a.user for a in Assignment.query.filter(Assignment.abstract_id == abstract.id,
                                                        Assignment.state.in_(ACTIVE_STATES))}

    def _reviewer_number(self, abstract, user, **kwargs):
        if not abstract.event.has_feature(FEATURE_NAME):
            return None
        from indico_reviewassign.logic import reviewer_numbers
        return reviewer_numbers(abstract).get(user.id)

    def _blind_mode(self, event, **kwargs):
        if not event.has_feature(FEATURE_NAME):
            return None
        return self.event_settings.get(event, 'blind_mode')

    def _recommendations(self, abstract, **kwargs):
        if not abstract.event.has_feature(FEATURE_NAME):
            return None
        from indico_reviewassign.logic import recommendation_counts
        return {str(rec.title): count for rec, count in sorted(recommendation_counts(abstract).items())}


class ReviewAssignFeature(EventFeature):
    name = FEATURE_NAME
    friendly_name = _('Review assignment')
    requires = {'abstracts'}
    description = _('Assign abstracts to individual reviewers, balance their workload, check for conflicts of '
                    'interest, and review single- or double-blind.')

    @classmethod
    def is_allowed_for_event(cls, event):
        return event.type == 'conference'

    @classmethod
    def enabled(cls, event, cloning):
        if cloning or AbstractReviewQuestion.query.filter_by(event_id=event.id, is_deleted=False).has_rows():
            return
        for position, (title, description) in enumerate(RUBRIC_QUESTIONS, 1):
            db.session.add(AbstractReviewQuestion(event_id=event.id, field_type='rating', title=str(title),
                                                  description=str(description), is_required=True,
                                                  position=position))
        db.session.flush()
