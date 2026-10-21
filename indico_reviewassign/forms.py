# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from wtforms.fields import BooleanField, IntegerField, SelectField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, NumberRange

from indico.web.forms.base import IndicoForm
from indico.web.forms.fields import IndicoEnumRadioField, PrincipalListField
from indico.web.forms.widgets import SwitchWidget

from indico_reviewassign import _
from indico_reviewassign.models.assignments import COIReason, Recommendation


class SettingsForm(IndicoForm):
    blind_mode = SelectField(_('Blind review'), choices=[
        ('double', _('Double-blind: reviewers do not see who wrote the abstract')),
        ('single', _('Single-blind: reviewers see the authors, authors never see the reviewers')),
        ('none', _('Open: reviewers see the authors')),
    ], description=_('Authors never see reviewer names in any mode. Double-blind hides the names, affiliations, '
                     'emails and biographies Indico holds; text the authors typed into the abstract itself is '
                     'shown as written.'))
    reviews_per_abstract = IntegerField(_('Reviews per abstract'), [InputRequired(), NumberRange(min=1, max=20)],
                                        description=_('How many reviewers auto-assign gives each abstract.'))
    max_per_reviewer = IntegerField(_('Maximum per reviewer'), [InputRequired(), NumberRange(min=0)],
                                    description=_('Auto-assign skips a reviewer who already has this many '
                                                  'assignments in the event. 0 means no limit.'))
    show_peer_reviews = BooleanField(_('Show other reviews after submitting'), widget=SwitchWidget(),
                                     description=_("Once reviewers have submitted their own review they can read "
                                                   "the others' on the same abstract, labelled Reviewer 1, 2, ..."))
    notify_on_assign = BooleanField(_('Email reviewers when assigned'), widget=SwitchWidget())


class PoolAddForm(IndicoForm):
    users = PrincipalListField(_('Reviewers'), [DataRequired()])


class AutoAssignForm(IndicoForm):
    per_abstract = IntegerField(_('Reviews per abstract'), [InputRequired(), NumberRange(min=1, max=20)])
    cap = IntegerField(_('Maximum per reviewer'), [InputRequired(), NumberRange(min=0)],
                       description=_('0 means no limit.'))


class ConflictForm(IndicoForm):
    reason = IndicoEnumRadioField(_('Reason'), [DataRequired()], enum=COIReason)
    comment = TextAreaField(_('Comment'), description=_('Optional. Seen only by the organisers and track '
                                                        'conveners, never by authors or other reviewers.'))


class ReviewFormBase(IndicoForm):
    @property
    def question_field_names(self):
        return [name for name in self._fields if name.startswith('question_')]

    @property
    def questions_data(self):
        return {k: v for k, v in self.data.items() if k.startswith('question_')}


def make_review_form(event):
    """A review form: the recommendation, one field per review question of the event, then the comment.

    The fields are created here, in that order, because WTForms renders them
    in the order they were created.
    """
    attrs = {'recommendation': IndicoEnumRadioField(_('Recommendation'), [DataRequired()], enum=Recommendation)}
    for question in event.abstract_review_questions:
        attrs[f'question_{question.id}'] = question.field.create_wtf_field()
    attrs['comment'] = TextAreaField(_('Comment'), render_kw={'rows': 6},
                                     description=_('Seen by the conveners and organisers, and by the other '
                                                   'reviewers of this abstract once they have submitted their own '
                                                   'review. Never shown to the authors.'))
    return type('ReviewForm', (ReviewFormBase,), attrs)
