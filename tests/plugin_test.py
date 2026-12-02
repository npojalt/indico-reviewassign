# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest
from flask import session

from indico.core.plugins import plugin_engine, url_for_plugin
from indico.modules.events.features.util import set_feature_enabled


@pytest.mark.usefixtures('request_context')
def test_management_menu_opens_the_settings_page(dummy_event, dummy_user):
    set_feature_enabled(dummy_event, 'reviewassign', True)
    dummy_event.update_principal(dummy_user, full_access=True)
    session.set_session_user(dummy_user)
    plugin = plugin_engine.get_plugin('reviewassign')
    item = plugin._add_management_sidemenu_item(None, dummy_event)
    assert item.url == url_for_plugin('reviewassign.settings', dummy_event)


@pytest.mark.usefixtures('request_context')
def test_abstract_managers_can_open_the_settings_page(dummy_event, create_user):
    from werkzeug.exceptions import Forbidden

    from indico_reviewassign.controllers import RHSettings

    abstracts_manager = create_user(401, email='abstracts@example.com')
    outsider = create_user(402, email='outsider@example.com')
    dummy_event.update_principal(abstracts_manager, add_permissions={'abstracts'})
    rh = RHSettings()
    rh.event = dummy_event
    session.set_session_user(abstracts_manager)
    rh._check_access()
    session.set_session_user(outsider)
    with pytest.raises(Forbidden):
        rh._check_access()
