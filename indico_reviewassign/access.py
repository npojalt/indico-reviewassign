# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""Who may do what. Every request handler checks through these."""

from indico_reviewassign.models.assignments import Assignment, AssignmentState


def can_manage_all(event, user):
    """Abstract managers run the board for every track."""
    return bool(user) and event.can_manage(user, permission='abstracts')


def can_manage_track(track, user):
    """Abstract managers, and the track's own conveners."""
    return bool(user) and (can_manage_all(track.event, user) or track.can_convene(user))


def board_tracks(event, user):
    """The tracks whose assignment board `user` may run, in display order."""
    if not user:
        return []
    return [t for t in event.tracks if can_manage_track(t, user)]


def can_use_board(event, user):
    return bool(board_tracks(event, user))


def has_assignments(event, user):
    """Whether the user has anything in a review queue here, including finished and declined work."""
    if not user:
        return False
    return (Assignment.query
            .filter(Assignment.event_id == event.id, Assignment.user_id == user.id,
                    Assignment.state != AssignmentState.removed)
            .has_rows())
