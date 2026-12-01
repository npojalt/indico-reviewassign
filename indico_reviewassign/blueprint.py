# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.plugins import IndicoPluginBlueprint

from indico_reviewassign.controllers import (RHAssign, RHAssignmentRemove, RHAttachment, RHAutoAssign, RHBlindReport,
                                             RHBlindResolve, RHBoard, RHBoardTrack, RHConflict, RHExcludeReview,
                                             RHPoolAdd, RHPoolImport, RHPoolRemove, RHQueue, RHRemind, RHRequestUpdate,
                                             RHReview, RHSettings)


# Every URL below 404s unless the event has the Review Assignment feature on.
blueprint = IndicoPluginBlueprint('reviewassign', __name__, url_prefix='/event/<int:event_id>',
                                  event_feature='reviewassign')

blueprint.add_url_rule('/manage/review-assignment/', 'settings', RHSettings, methods=('GET', 'POST'))

blueprint.add_url_rule('/review-assignment/', 'board', RHBoard)
blueprint.add_url_rule('/review-assignment/<int:track_id>/', 'board_track', RHBoardTrack)
blueprint.add_url_rule('/review-assignment/<int:track_id>/pool/add', 'pool_add', RHPoolAdd, methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/pool/import', 'pool_import', RHPoolImport,
                       methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/pool/<int:user_id>/remove', 'pool_remove', RHPoolRemove,
                       methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/assign', 'assign', RHAssign, methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/assignments/<int:assignment_id>/remove',
                       'assignment_remove', RHAssignmentRemove, methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/auto-assign', 'auto_assign', RHAutoAssign,
                       methods=('GET', 'POST'))
blueprint.add_url_rule('/review-assignment/<int:track_id>/assignments/<int:assignment_id>/request-update',
                       'request_update', RHRequestUpdate, methods=('GET', 'POST'))
blueprint.add_url_rule('/review-assignment/<int:track_id>/assignments/<int:assignment_id>/remind', 'remind',
                       RHRemind, methods=('POST',))
blueprint.add_url_rule('/review-assignment/<int:track_id>/assignments/<int:assignment_id>/exclude',
                       'exclude_review', RHExcludeReview, methods=('GET', 'POST'))
blueprint.add_url_rule('/review-assignment/<int:track_id>/blind-reports/<int:report_id>/close', 'blind_resolve',
                       RHBlindResolve, methods=('POST',))

blueprint.add_url_rule('/review-queue/', 'queue', RHQueue)
blueprint.add_url_rule('/review-queue/<int:assignment_id>/', 'review', RHReview, methods=('GET', 'POST'))
blueprint.add_url_rule('/review-queue/<int:assignment_id>/conflict', 'conflict', RHConflict,
                       methods=('GET', 'POST'))
blueprint.add_url_rule('/review-queue/<int:assignment_id>/identifying-information', 'blind_report', RHBlindReport,
                       methods=('GET', 'POST'))
blueprint.add_url_rule('/review-queue/<int:assignment_id>/files/<int:file_id>/<filename>', 'attachment',
                       RHAttachment)
