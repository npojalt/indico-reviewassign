# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from wtforms.fields import BooleanField, IntegerField, SelectField, StringField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional, ValidationError
from wtforms_sqlalchemy.fields import QuerySelectField

from indico.util.placeholders import render_placeholder_info
from indico.web.forms.base import IndicoForm
from indico.web.forms.fields import IndicoEnumRadioField, IndicoRadioField, PrincipalListField
from indico.web.forms.widgets import SwitchWidget

from indico_reviewassign import _
from indico_reviewassign.emails import ASSIGNED, CONTEXTS, REMINDER, missing_placeholders
from indico_reviewassign.logic import FIELD_ALWAYS, FIELD_NEVER, FIELD_NOT_DOUBLE, rubric_questions
from indico_reviewassign.models.assignments import BlindLocation, COIReason, Recommendation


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
    notify_on_assign = BooleanField(_('Email reviewers when assigned'), widget=SwitchWidget(),
                                    description=_('One email per reviewer for each batch of assignments.'))
    lock_after_submit = BooleanField(_('Lock reviews once submitted'), widget=SwitchWidget(),
                                     description=_('A reviewer cannot change a submitted review -- after reading '
                                                   "the others' or the discussion -- unless a convener asks for "
                                                   'an update, or the authors revise the abstract.'))
    notify_on_revision = BooleanField(_('Ask reviewers to look again after a revision'), widget=SwitchWidget(),
                                      description=_('Emails the reviewers who already reviewed an abstract when '
                                                    'its authors revise it. Their reviews are marked '
                                                    '"pre-revision" either way.'))
    count_pre_revision_scores = BooleanField(_('Count pre-revision scores'), widget=SwitchWidget(),
                                             description=_('Off: a review written before the latest revision '
                                                           'is left out of the score used for ranking until its '
                                                           "reviewer updates it. Indico's own judgment page "
                                                           'always averages every review.'))


class _EmailFields:
    """Subject and body for the two reviewer emails, filled with the text in use (see `emails.py`)."""

    assigned_subject = StringField(_('Subject'), [Length(max=200)])
    assigned_body = TextAreaField(_('Body'), render_kw={'rows': 14})
    reminder_subject = StringField(_('Subject'), [Length(max=200)])
    reminder_body = TextAreaField(_('Body'), render_kw={'rows': 12})

    #: (email kind, subject field, body field), in page order.
    email_fields = ((ASSIGNED, 'assigned_subject', 'assigned_body'),
                    (REMINDER, 'reminder_subject', 'reminder_body'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for kind, _subject, body in self.email_fields:
            self[body].description = render_placeholder_info(CONTEXTS[kind])

    def _validate_email_body(self, kind, field):
        missing = missing_placeholders(kind, field.data or '')
        if field.data and missing:
            raise ValidationError(_('Missing placeholders: {}').format(', '.join(sorted(missing))))

    def validate_assigned_body(self, field):
        self._validate_email_body(ASSIGNED, field)

    def validate_reminder_body(self, field):
        self._validate_email_body(REMINDER, field)


FIELD_VISIBILITY_CHOICES = [
    (FIELD_NOT_DOUBLE, _('Shown, except in double-blind')),
    (FIELD_ALWAYS, _('Always shown')),
    (FIELD_NEVER, _('Never shown to reviewers')),
]


def make_settings_form(event):
    """The settings form plus one visibility choice per custom abstract field."""
    attrs = {}
    for field in event.contribution_fields:
        if field.is_active:
            attrs[f'field_{field.id}'] = SelectField(field.title, choices=FIELD_VISIBILITY_CHOICES,
                                                     default=FIELD_NOT_DOUBLE)
    form_cls = type('SettingsFormWithFields', (_EmailFields, SettingsForm), attrs)
    form_cls.field_names = list(attrs)
    form_cls.email_field_names = [name for _kind, *names in _EmailFields.email_fields for name in names]
    return form_cls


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


class RequestUpdateForm(IndicoForm):
    note = TextAreaField(_('What should the reviewer look at?'), render_kw={'rows': 4},
                         description=_('Optional. Included in the email to the reviewer.'))


class BlindReportForm(IndicoForm):
    location = SelectField(_('Where is it?'), [DataRequired()])
    comment = TextAreaField(_('What gives the authors away?'), [DataRequired()], render_kw={'rows': 4},
                            description=_('Seen by the conveners and organisers only.'))
    action = IndicoRadioField(_('What would you like to do?'), [DataRequired()], choices=[
        ('continue', _('Carry on reviewing it on its merits')),
        ('step_aside', _('Step aside, so that the conveners find another reviewer')),
    ], default='continue')

    def __init__(self, *args, fields, can_step_aside, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(loc.name, loc.title) for loc in BlindLocation if loc != BlindLocation.custom_field]
        choices[3:3] = [(f'field:{f.id}', f.title) for f in fields]
        self.location.choices = choices
        if not can_step_aside:
            del self.action


class ExcludeReviewForm(IndicoForm):
    reason = TextAreaField(_('Reason'), [DataRequired()], render_kw={'rows': 3},
                           description=_('Kept with the excluded review, and written to the event log.'))


class ReviewFormBase(IndicoForm):
    @property
    def question_field_names(self):
        return [name for name in self._fields if name.startswith('question_')]

    @property
    def questions_data(self):
        return {k: v for k, v in self.data.items() if k.startswith('question_')}

    @property
    def contrib_type_data(self):
        return self.contrib_type.data if 'contrib_type' in self else None


def make_review_form(event):
    """A review form: the recommendation, one field per rubric question, the contribution type, the comment.

    The fields are created here, in that order, because WTForms renders them
    in the order they were created. The yes/no recommendation questions are
    left out: they are filled in from the recommendation.
    """
    attrs = {'recommendation': IndicoEnumRadioField(_('Recommendation'), [DataRequired()], enum=Recommendation)}
    for question in rubric_questions(event):
        attrs[f'question_{question.id}'] = question.field.create_wtf_field()
    if event.contribution_types.count():
        attrs['contrib_type'] = QuerySelectField(
            _('Proposed contribution type'), [Optional()], allow_blank=True, blank_text=_('No preference'),
            query_factory=lambda: event.contribution_types, get_label='name',
            description=_('Used when you recommend accepting it, or keeping it in reserve.'))
    attrs['comment'] = TextAreaField(_('Comment'), render_kw={'rows': 6},
                                     description=_('Seen by the conveners and organisers, and by the other '
                                                   'reviewers of this abstract once they have submitted their own '
                                                   'review. The conveners may pass it on to the authors, signed '
                                                   '"Reviewer n" -- never with your name.'))
    return type('ReviewForm', (ReviewFormBase,), attrs)
