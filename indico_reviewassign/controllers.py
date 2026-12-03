# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from collections import defaultdict

from flask import flash, redirect, request, session
from werkzeug.exceptions import Forbidden, NotFound

from indico.core.db import db
from indico.core.plugins import url_for_plugin
from indico.modules.events.abstracts.models.abstracts import Abstract
from indico.modules.events.abstracts.models.files import AbstractFile
from indico.modules.events.controllers.base import RHDisplayEventBase
from indico.modules.events.management.controllers.base import RHManageEventBase
from indico.modules.events.tracks.models.tracks import Track
from indico.modules.logs.models.entries import EventLogRealm, LogKind
from indico.modules.users import User
from indico.web.forms.base import FormDefaults

from indico_reviewassign import _, emails
from indico_reviewassign.access import board_tracks, can_manage_track
from indico_reviewassign.forms import (AutoAssignForm, BlindReportForm, ConflictForm, ExcludeReviewForm, PoolAddForm,
                                       RequestUpdateForm, make_review_form, make_settings_form)
from indico_reviewassign.logic import (AssignmentError, active_assignments, apply_plan, assign, can_edit_review,
                                       candidate_abstracts, declare_conflict, exclude_review, is_conflicted,
                                       is_open_for_review, needs_replacement, open_blind_reports, plan_auto_assign,
                                       pool_users, recommendation_counts, recommendation_questions, remove_assignment,
                                       report_blind, request_update, resolve_blind_report, reviewer_numbers,
                                       submit_review, visible_field_values, workload)
from indico_reviewassign.models.assignments import (ACTIVE_STATES, Assignment, AssignmentState, BlindLocation,
                                                    BlindReport, BlindReportState, Recommendation, ReviewerPoolEntry)
from indico_reviewassign.notifications import (notify_assigned, notify_blind_report, notify_reminder,
                                               notify_replacement_needed, notify_update_requested)
from indico_reviewassign.views import WPReviewAssignBoard, WPReviewAssignQueue, WPReviewAssignSettings


def _settings(event):
    """The plugin's event settings proxy. Imported late: the plugin module imports this one."""
    from indico_reviewassign.plugin import ReviewAssignPlugin
    return ReviewAssignPlugin.event_settings


# --- organisers and conveners --------------------------------------------------------------------------------


class RHBoardBase(RHDisplayEventBase):
    #: Read by core when building links to its abstract pages from ours.
    management = False

    def _check_access(self):
        RHDisplayEventBase._check_access(self)
        if not session.user:
            raise Forbidden


class RHBoard(RHBoardBase):
    """The way in: straight to the board if the user runs only one track."""

    def _process(self):
        tracks = board_tracks(self.event, session.user)
        if not tracks:
            raise Forbidden(_('You do not convene any track of this event.'))
        if len(tracks) == 1:
            return redirect(url_for_plugin('reviewassign.board_track', tracks[0]))
        per_abstract = _settings(self.event).get(self.event, 'reviews_per_abstract')
        summary = []
        for track in tracks:
            abstracts = candidate_abstracts(track)
            short = sum(1 for a in abstracts if len(active_assignments(a, track)) < per_abstract)
            summary.append((track, len(abstracts), short, len(needs_replacement(track, per_abstract))))
        return WPReviewAssignBoard.render_template('board_index.html', self.event, summary=summary,
                                                   per_abstract=per_abstract)


class RHTrackBase(RHBoardBase):
    # Arguments beyond the track's own locator must be listed, or core's URL
    # normalisation rejects the request as "invalid data".
    normalize_url_spec = {'locators': {lambda self: self.track},
                          'preserved_args': {'user_id', 'assignment_id', 'report_id'}}

    def _process_args(self):
        RHBoardBase._process_args(self)
        self.track = Track.query.with_parent(self.event).filter_by(id=request.view_args['track_id']).first_or_404()

    def _check_access(self):
        RHBoardBase._check_access(self)
        if not can_manage_track(self.track, session.user):
            raise Forbidden

    def _back(self, **kwargs):
        return redirect(url_for_plugin('reviewassign.board_track', self.track, **kwargs))


class RHBoardTrack(RHTrackBase):
    def _process(self):
        settings = _settings(self.event)
        per_abstract = settings.get(self.event, 'reviews_per_abstract')
        pool = pool_users(self.track)
        abstracts = candidate_abstracts(self.track)
        assignments = defaultdict(list)
        for assignment in (Assignment.query
                           .filter(Assignment.track_id == self.track.id, Assignment.state != AssignmentState.removed)
                           .order_by(Assignment.id)):
            assignments[assignment.abstract_id].append(assignment)
        ineligible = {a.id: [u.full_name for u in pool if is_conflicted(a, u)] for a in abstracts}
        reported = {r.abstract_id for r in BlindReport.query.filter(BlindReport.abstract_id.in_([a.id for a in
                                                                                                abstracts]))}
        auto_form = AutoAssignForm(obj=FormDefaults(per_abstract=per_abstract,
                                                    cap=settings.get(self.event, 'max_per_reviewer')),
                                   formdata=None)
        return WPReviewAssignBoard.render_template(
            'board_track.html', self.event, track=self.track, tracks=board_tracks(self.event, session.user),
            pool=pool, workload=workload(self.event, pool), abstracts=abstracts, assignments=assignments,
            ineligible=ineligible, per_abstract=per_abstract, auto_form=auto_form, pool_form=PoolAddForm(),
            replacements=needs_replacement(self.track, per_abstract), recommendation_counts=recommendation_counts,
            blind_reports=open_blind_reports(self.track), reported=reported, ACTIVE_STATES=ACTIVE_STATES,
            AssignmentState=AssignmentState, BlindReportState=BlindReportState)


class RHPoolAdd(RHTrackBase):
    def _process(self):
        form = PoolAddForm()
        if form.validate_on_submit():
            added = 0
            for user in form.users.data:
                if not isinstance(user, User):
                    continue
                if not ReviewerPoolEntry.query.filter_by(track_id=self.track.id, user_id=user.id).has_rows():
                    db.session.add(ReviewerPoolEntry(event_id=self.event.id, track=self.track, user=user))
                    added += 1
            db.session.flush()
            flash(_('{} reviewer(s) added to the pool.').format(added), 'success')
        else:
            flash(_('Choose at least one person to add.'), 'error')
        return self._back(_anchor='pool')


class RHPoolRemove(RHTrackBase):
    def _process_POST(self):
        entry = ReviewerPoolEntry.query.filter_by(track_id=self.track.id,
                                                  user_id=request.view_args['user_id']).first_or_404()
        db.session.delete(entry)
        db.session.flush()
        flash(_('{} removed from the pool. Their existing assignments are kept.').format(entry.user.full_name),
              'success')
        return self._back(_anchor='pool')


class RHPoolImport(RHTrackBase):
    """Copy the track's core reviewers into the pool. Their core reviewing rights are left as they are."""

    def _process_POST(self):
        from indico_reviewassign.util import expand_principals
        users = expand_principals(self.track.get_manager_list(permission='review'))
        added = 0
        for user in sorted(users, key=lambda u: u.id):
            if not ReviewerPoolEntry.query.filter_by(track_id=self.track.id, user_id=user.id).has_rows():
                db.session.add(ReviewerPoolEntry(event_id=self.event.id, track=self.track, user=user))
                added += 1
        db.session.flush()
        flash(_("{} reviewer(s) imported from the track's Indico reviewers.").format(added), 'success')
        return self._back(_anchor='pool')


class RHAssign(RHTrackBase):
    """Assign the ticked abstracts to one reviewer."""

    def _process_POST(self):
        user = User.get(request.form.get('user_id', type=int))
        if user is None or user not in pool_users(self.track):
            flash(_('Choose a reviewer from the pool.'), 'error')
            return self._back()
        ids = request.form.getlist('abstract_id', type=int)
        if not ids:
            flash(_('Tick at least one abstract.'), 'error')
            return self._back()
        created = []
        for abstract in Abstract.query.with_parent(self.event).filter(Abstract.id.in_(ids)):
            try:
                created.append(assign(abstract, self.track, user, session.user))
            except AssignmentError as exc:
                flash(str(exc), 'warning')
        if created:
            if _settings(self.event).get(self.event, 'notify_on_assign'):
                notify_assigned(created)
            flash(_('{count} abstract(s) assigned to {name}.').format(count=len(created), name=user.full_name),
                  'success')
        return self._back()


class RHAssignmentRemove(RHTrackBase):
    def _process_POST(self):
        assignment = Assignment.query.filter_by(id=request.view_args['assignment_id'],
                                                track_id=self.track.id).first_or_404()
        if assignment.state in ACTIVE_STATES:
            remove_assignment(assignment, session.user)
            flash(_('Assignment removed.'), 'success')
        return self._back()


class RHAssignmentActionBase(RHTrackBase):
    def _process_args(self):
        RHTrackBase._process_args(self)
        self.assignment = Assignment.query.filter_by(id=request.view_args['assignment_id'],
                                                     track_id=self.track.id).first_or_404()


class RHRequestUpdate(RHAssignmentActionBase):
    """Open a submitted review again, and ask its reviewer to look at it."""

    def _process(self):
        form = RequestUpdateForm()
        if form.validate_on_submit():
            try:
                request_update(self.assignment, session.user, form.note.data)
            except AssignmentError as exc:
                flash(str(exc), 'error')
            else:
                notify_update_requested(self.assignment)
                flash(_('{} has been asked to update their review.').format(self.assignment.user.full_name),
                      'success')
            return self._back()
        return WPReviewAssignBoard.render_template('request_update.html', self.event, track=self.track,
                                                   assignment=self.assignment, form=form)


class RHRemind(RHAssignmentActionBase):
    """Email a reviewer again about a review they still owe."""

    def _process_POST(self):
        assignment = self.assignment
        if (assignment.state == AssignmentState.completed and assignment.update_requested_dt is not None
                and is_open_for_review(assignment.abstract)):
            notify_update_requested(assignment)
        elif assignment.state == AssignmentState.assigned and is_open_for_review(assignment.abstract):
            notify_reminder(assignment)
        else:
            flash(_('There is nothing outstanding to remind {} about.').format(assignment.user.full_name), 'warning')
            return self._back()
        assignment.abstract.log(EventLogRealm.reviewing, LogKind.other, 'Review assignment',
                                f'Reviewer reminded about {assignment.abstract.verbose_title}', session.user,
                                data={'Reviewer': assignment.user.full_name})
        flash(_('Reminder sent to {}.').format(assignment.user.full_name), 'success')
        return self._back()


class RHBlindResolve(RHTrackBase):
    def _process_POST(self):
        report = (BlindReport.query
                  .filter(BlindReport.id == request.view_args['report_id'],
                          BlindReport.assignment.has(track_id=self.track.id))
                  .first_or_404())
        state = BlindReportState.dismissed if request.form.get('state') == 'dismissed' else BlindReportState.handled
        resolve_blind_report(report, session.user, state)
        flash(_('Report closed.'), 'success')
        return self._back()


class RHExcludeReview(RHAssignmentActionBase):
    """Take a review out of judging -- e.g. one written knowing who the authors are."""

    def _process(self):
        form = ExcludeReviewForm()
        if form.validate_on_submit():
            try:
                exclude_review(self.assignment, session.user, form.reason.data)
            except AssignmentError as exc:
                flash(str(exc), 'error')
            else:
                notify_replacement_needed(self.assignment)
                flash(_('The review by {} has been excluded from judging. Assign a replacement below.')
                      .format(self.assignment.user.full_name), 'success')
            return self._back()
        return WPReviewAssignBoard.render_template('exclude_review.html', self.event, track=self.track,
                                                   assignment=self.assignment, form=form,
                                                   reports=[r for r in open_blind_reports(self.track)
                                                            if r.abstract_id == self.assignment.abstract_id])


class RHAutoAssign(RHTrackBase):
    """Preview an auto-assign run on GET; carry it out on POST.

    The POST recomputes the plan rather than trusting the preview: something
    may have changed in between, and the plan is cheap and deterministic.
    """

    def _process(self):
        # The preview is a GET from a plain form; only the POST that makes the
        # assignments needs (and carries) a CSRF token.
        form = AutoAssignForm(formdata=request.values, meta={'csrf': request.method == 'POST'})
        if not form.validate():
            flash(_('Check the auto-assign numbers.'), 'error')
            return self._back()
        pairs, shortfalls = plan_auto_assign(self.track, form.per_abstract.data, form.cap.data or None)
        if request.method == 'POST' and request.form.get('confirm'):
            created = apply_plan(pairs, self.track, session.user)
            if created and _settings(self.event).get(self.event, 'notify_on_assign'):
                notify_assigned(created)
            flash(_('Auto-assign made {} assignment(s).').format(len(created)), 'success')
            if shortfalls:
                flash(_('{} abstract(s) could not get enough reviewers -- add people to the pool or raise the '
                        'maximum.').format(len(shortfalls)), 'warning')
            return self._back()
        by_user = defaultdict(list)
        for abstract, user in pairs:
            by_user[user].append(abstract)
        return WPReviewAssignBoard.render_template('auto_assign_preview.html', self.event, track=self.track,
                                                   form=form, pairs=pairs, by_user=by_user, shortfalls=shortfalls)


class RHSettings(RHManageEventBase):
    # The menu entry is offered to abstract managers too, not only full managers.
    PERMISSION = 'abstracts'

    def _process(self):
        settings = _settings(self.event)
        values = settings.get_all(self.event)
        form_cls = make_settings_form(self.event)
        defaults = {k: v for k, v in values.items()
                    if k not in ('field_visibility', *emails.SETTINGS.values())}
        defaults.update({f'field_{k}': v for k, v in values['field_visibility'].items()})
        for kind, subject_name, body_name in form_cls.email_fields:
            text = emails.custom_email(self.event, kind) or emails.default_email(kind)
            defaults.update({subject_name: text['subject'], body_name: text['body']})
        form = form_cls(obj=FormDefaults(**defaults))
        if form.validate_on_submit():
            data = form.data
            visibility = dict(values['field_visibility'])
            for name in form.field_names:
                visibility[name.removeprefix('field_')] = data.pop(name)
            for kind, subject_name, body_name in form.email_fields:
                data[emails.SETTINGS[kind]] = emails.normalize_email(kind, data.pop(subject_name),
                                                                     data.pop(body_name))
            settings.set_multi(self.event, dict(data, field_visibility=visibility))
            flash(_('Settings saved.'), 'success')
            return redirect(url_for_plugin('reviewassign.settings', self.event))
        customized = {kind: emails.custom_email(self.event, kind) is not None for kind in emails.CONTEXTS}
        return WPReviewAssignSettings.render_template('settings.html', self.event, form=form,
                                                      tracks=board_tracks(self.event, session.user),
                                                      customized=customized)


# --- reviewers -------------------------------------------------------------------------------------------------


class RHQueue(RHBoardBase):
    def _process(self):
        assignments = (Assignment.query
                       .filter(Assignment.event_id == self.event.id, Assignment.user_id == session.user.id,
                               Assignment.state != AssignmentState.removed)
                       .order_by(Assignment.id)
                       .all())
        groups = defaultdict(list)
        for assignment in assignments:
            # Work on an abstract that has since been decided or withdrawn is
            # neither to do nor done: it is closed.
            if assignment.state == AssignmentState.assigned and not is_open_for_review(assignment.abstract):
                groups['closed'].append(assignment)
            elif assignment.state == AssignmentState.completed and assignment.update_requested_dt is not None:
                groups['update' if is_open_for_review(assignment.abstract) else AssignmentState.completed].append(
                    assignment)
            elif assignment.state in (AssignmentState.stepped_aside, AssignmentState.excluded):
                groups[AssignmentState.declined_coi].append(assignment)
            else:
                groups[assignment.state].append(assignment)
        return WPReviewAssignQueue.render_template('queue.html', self.event, groups=groups,
                                                   AssignmentState=AssignmentState)


class RHAssignmentBase(RHBoardBase):
    """A reviewer's own assignment. Anyone else gets a 403, organisers included.

    Organisers have core's pages for an abstract; this one exists for the
    assigned reviewer, and it shows what the blind mode allows, nothing more.
    """

    normalize_url_spec = {'locators': {lambda self: self.assignment}, 'preserved_args': {'file_id', 'filename'}}
    allowed_states = ACTIVE_STATES

    def _process_args(self):
        RHBoardBase._process_args(self)
        self.assignment = Assignment.query.filter_by(id=request.view_args['assignment_id'],
                                                     event_id=self.event.id).first_or_404()

    def _check_access(self):
        RHBoardBase._check_access(self)
        if self.assignment.user != session.user:
            raise Forbidden
        if self.assignment.state not in self.allowed_states or self.assignment.abstract.is_deleted:
            raise NotFound(_('This assignment is no longer open to you.'))


class RHReview(RHAssignmentBase):
    allowed_states = (*ACTIVE_STATES, AssignmentState.declined_coi, AssignmentState.stepped_aside,
                      AssignmentState.excluded)

    def _process(self):
        assignment = self.assignment
        abstract = assignment.abstract
        settings = _settings(self.event)
        blind_mode = settings.get(self.event, 'blind_mode')
        form = None
        if can_edit_review(assignment):
            form_cls = make_review_form(self.event)
            defaults = {'contrib_type': abstract.submitted_contrib_type}
            if assignment.review is not None:
                review = assignment.review
                record = review.reviewassign_recommendation
                defaults = {f'question_{r.question.id}': r.value for r in review.ratings}
                defaults['contrib_type'] = review.proposed_contribution_type
                if record is not None:
                    defaults.update(recommendation=record.recommendation, comment=record.comment)
            form = form_cls(obj=FormDefaults(**defaults))
            if form.validate_on_submit():
                try:
                    submit_review(assignment, form.recommendation.data, form.comment.data, form.questions_data,
                                  contrib_type=form.contrib_type_data)
                except AssignmentError as exc:
                    flash(str(exc), 'error')
                else:
                    flash(_('Your review has been saved.'), 'success')
                    return redirect(url_for_plugin('reviewassign.review', self.event, assignment_id=assignment.id))
        show_peers = settings.get(self.event, 'show_peer_reviews')
        peer_reviews = []
        if assignment.state == AssignmentState.completed and show_peers:
            numbers = reviewer_numbers(abstract)
            peers = (Assignment.query
                     .filter(Assignment.abstract_id == abstract.id, Assignment.state == AssignmentState.completed,
                             Assignment.id != assignment.id)
                     .order_by(Assignment.id))
            peer_reviews = [(numbers[a.user_id], a) for a in peers if a.review is not None]
        from indico_reviewassign.contract import discussion_url, first_value

        # The discussion opens only once the reviewer has written their own
        # review, so it cannot sway them.
        discussion = (first_value(discussion_url, abstract)
                      if assignment.state == AssignmentState.completed else None)
        return WPReviewAssignQueue.render_template(
            'review.html', self.event, assignment=assignment, abstract=abstract, form=form,
            blind_mode=blind_mode, show_peers=show_peers, peer_reviews=peer_reviews,
            my_number=reviewer_numbers(abstract)[assignment.user_id],
            field_values=visible_field_values(abstract, blind_mode), discussion_url=discussion,
            own_questions={q.id for q, __ in recommendation_questions(self.event)},
            locked=assignment.review is not None and form is None and is_open_for_review(abstract),
            can_report=(blind_mode == 'double' and assignment.state in ACTIVE_STATES
                        and is_open_for_review(abstract)),
            Recommendation=Recommendation, AssignmentState=AssignmentState)


class RHConflict(RHAssignmentBase):
    allowed_states = (AssignmentState.assigned,)

    def _check_access(self):
        RHAssignmentBase._check_access(self)
        if not is_open_for_review(self.assignment.abstract):
            raise NotFound(_('This abstract is no longer under review.'))

    def _process(self):
        form = ConflictForm()
        if form.validate_on_submit():
            declare_conflict(self.assignment, form.reason.data, form.comment.data)
            notify_replacement_needed(self.assignment)
            flash(_('Thank you. The abstract has been taken out of your queue and the conveners have been asked to '
                    'find another reviewer.'), 'success')
            return redirect(url_for_plugin('reviewassign.queue', self.event))
        return WPReviewAssignQueue.render_template('conflict.html', self.event, assignment=self.assignment,
                                                   form=form)


class RHAttachment(RHAssignmentBase):
    """Serve an abstract's attachment to its assigned reviewer, who has no core access to it."""

    def _process(self):
        file = AbstractFile.query.filter_by(id=request.view_args['file_id'],
                                            abstract_id=self.assignment.abstract_id).first_or_404()
        return file.send()


class RHBlindReport(RHAssignmentBase):
    """A reviewer reports that a double-blind abstract gives its authors away."""

    def _check_access(self):
        RHAssignmentBase._check_access(self)
        if (not is_open_for_review(self.assignment.abstract)
                or _settings(self.event).get(self.event, 'blind_mode') != 'double'):
            raise NotFound(_('This abstract is not under double-blind review.'))

    def _process(self):
        assignment = self.assignment
        fields = [fv.contribution_field for fv in visible_field_values(assignment.abstract, 'double')]
        can_step_aside = assignment.state == AssignmentState.assigned
        form = BlindReportForm(fields=fields, can_step_aside=can_step_aside)
        if form.validate_on_submit():
            location, field = form.location.data, None
            if location.startswith('field:'):
                field = next(f for f in fields if f.id == int(location.removeprefix('field:')))
                location = BlindLocation.custom_field
            else:
                location = BlindLocation[location]
            step_aside = can_step_aside and form.action.data == 'step_aside'
            try:
                report = report_blind(assignment, location, form.comment.data, field=field, step_aside=step_aside)
            except AssignmentError as exc:
                flash(str(exc), 'error')
            else:
                notify_blind_report(report)
                if step_aside:
                    flash(_('Thank you. The abstract has left your queue and the conveners have been asked to find '
                            'another reviewer.'), 'success')
                    return redirect(url_for_plugin('reviewassign.queue', self.event))
                flash(_('Thank you. The conveners have been told; please review the abstract on its merits.'),
                      'success')
            return redirect(url_for_plugin('reviewassign.review', self.event, assignment_id=assignment.id))
        return WPReviewAssignQueue.render_template('blind_report.html', self.event, assignment=assignment, form=form)
