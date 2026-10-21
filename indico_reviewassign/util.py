# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.db.sqlalchemy.principals import PrincipalType


def expand_principals(principals):
    """Resolve users, groups and roles from an ACL into a set of users."""
    users = set()
    for principal in principals:
        ptype = getattr(principal, 'principal_type', None)
        if ptype == PrincipalType.user:
            users.add(principal)
        elif ptype in (PrincipalType.event_role, PrincipalType.category_role):
            users |= set(principal.members)
        elif ptype in (PrincipalType.local_group, PrincipalType.multipass_group):
            users |= set(principal.get_members())
    return {u for u in users if not u.is_deleted}


def track_conveners(track):
    """Users who convene a track, falling back to the event's abstract managers."""
    event = track.event
    users = expand_principals(track.get_manager_list(permission='convene'))
    users |= expand_principals(event.get_manager_list(permission='convene_all_abstracts'))
    users = {u for u in users if track.can_convene(u)}
    return users or abstract_managers(event)


def abstract_managers(event):
    """Users explicitly managing the event's abstracts, else the event's creator."""
    users = expand_principals(event.get_manager_list(permission='abstracts'))
    return users or {event.creator}


def committee_for(abstract):
    """Conveners of every track the abstract is reviewed in, or its event's abstract managers."""
    users = set()
    for track in abstract.reviewed_for_tracks:
        users |= track_conveners(track)
    return users or abstract_managers(abstract.event)
