# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.plugins import WPJinjaMixinPlugin
from indico.modules.events.management.views import WPEventManagement
from indico.modules.events.views import WPConferenceDisplayBase


class WPReviewAssignBoard(WPJinjaMixinPlugin, WPConferenceDisplayBase):
    menu_entry_plugin = 'reviewassign'
    menu_entry_name = 'board'


class WPReviewAssignQueue(WPJinjaMixinPlugin, WPConferenceDisplayBase):
    menu_entry_plugin = 'reviewassign'
    menu_entry_name = 'queue'
    #: What core's own abstract pages load: the rating widget of the review
    #: questions is styled and driven by these.
    bundles = ('module_events.abstracts.js', 'module_events.abstracts.css', 'markdown.js')


class WPReviewAssignSettings(WPJinjaMixinPlugin, WPEventManagement):
    sidemenu_option = 'reviewassign'
