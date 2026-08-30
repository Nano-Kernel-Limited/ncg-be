"""
Staff API.

Mounted only by roles that serve staff — never by `edge-capture`, which runs
outside the national data centre and has no business answering a question about
the hierarchy.
"""

from django.urls import path

from .views import auth, capture, estate, insights, org, people, scheduling

app_name = "api"

urlpatterns = [
    # auth — the platform owns the whole credential lifecycle
    path("auth/login", auth.LoginView.as_view(), name="login"),
    path("auth/me", auth.MeView.as_view(), name="me"),
    path("auth/password", auth.ChangePasswordView.as_view(), name="change-password"),

    # hierarchy
    path("org/tree", org.TreeView.as_view(), name="org-tree"),
    path("org/nodes/<int:node_id>", org.NodeDetailView.as_view(), name="org-node"),
    path("org/summary", org.SummaryView.as_view(), name="org-summary"),

    # people and authority
    path("people/users", people.UserListView.as_view(), name="user-list"),
    path("people/users/<int:user_id>", people.UserDetailView.as_view(), name="user-detail"),
    path("people/roles/grantable", people.GrantableRolesView.as_view(), name="grantable-roles"),
    path("people/assignments/<int:assignment_id>/revoke",
         people.RevokeRoleView.as_view(), name="revoke-role"),

    # estate
    path("estate/classrooms", estate.ClassroomListView.as_view(), name="classroom-list"),
    path("estate/devices", estate.DeviceListView.as_view(), name="device-list"),

    # scheduling
    path("scheduling/subjects", scheduling.SubjectListView.as_view(), name="subject-list"),
    path("scheduling/sessions", scheduling.SessionListView.as_view(), name="session-list"),
    path("scheduling/sessions/mine", scheduling.MySessionsView.as_view(), name="session-mine"),
    path("scheduling/sessions/for-school",
         scheduling.SchoolSessionsView.as_view(), name="session-for-school"),
    path("scheduling/sessions/<int:session_id>",
         scheduling.SessionDetailView.as_view(), name="session-detail"),
    path("scheduling/sessions/<int:session_id>/expand",
         scheduling.SessionExpandView.as_view(), name="session-expand"),
    path("scheduling/sessions/<int:session_id>/invitations",
         scheduling.SessionInvitationsView.as_view(), name="session-invitations"),
    path("scheduling/sessions/<int:session_id>/go-live",
         scheduling.SessionGoLiveView.as_view(), name="session-go-live"),
    path("scheduling/sessions/<int:session_id>/end-live",
         scheduling.SessionEndLiveView.as_view(), name="session-end-live"),
    path("scheduling/sessions/<int:session_id>/publisher-token",
         scheduling.PublisherTokenView.as_view(), name="session-publisher-token"),
    path("scheduling/sessions/<int:session_id>/stage-token",
         scheduling.SessionStageTokenView.as_view(), name="session-stage-token"),
    path("scheduling/sessions/<int:session_id>/classroom-stage-token",
         scheduling.SessionClassroomStageTokenView.as_view(), name="session-classroom-stage-token"),
    path("scheduling/sessions/<int:session_id>/engagement",
         scheduling.SessionEngagementLogView.as_view(), name="session-engagement-log"),
    path("scheduling/sessions/<int:session_id>/recording/start",
         scheduling.SessionRecordingStartView.as_view(), name="session-recording-start"),
    path("scheduling/sessions/<int:session_id>/recordings",
         capture.SessionRecordingsView.as_view(), name="session-recordings"),
    path("scheduling/sessions/<int:session_id>/recordings/<int:recording_id>/file",
         capture.RecordingFileView.as_view(), name="recording-file"),

    # capture and review
    path("capture/sessions/<int:session_id>/trigger",
         capture.TriggerCaptureView.as_view(), name="capture-trigger"),
    path("capture/sessions/<int:session_id>/review",
         capture.ReviewQueueView.as_view(), name="review-queue"),
    path("capture/frames/<int:frame_id>/image",
         capture.FrameImageView.as_view(), name="frame-image"),
    path("capture/frames/confirm", capture.ConfirmFramesView.as_view(), name="frames-confirm"),
    path("capture/frames/<int:frame_id>/correct",
         capture.CorrectFrameView.as_view(), name="frame-correct"),

    # reporting
    path("insights/attendance", insights.AttendanceSummaryView.as_view(), name="attendance"),
    path("insights/breakdown", insights.BreakdownView.as_view(), name="insights-breakdown"),
    path("insights/recordings/completion", insights.RecordingCompletionView.as_view(), name="insights-recordings"),
    path("insights/no-shows", insights.NoShowView.as_view(), name="insights-no-shows"),
    path("insights/teachers", insights.TeacherCompositionView.as_view(), name="insights-teachers"),
    path("insights/punctuality", insights.PunctualityView.as_view(), name="insights-punctuality"),
    path("insights/attendance/trend", insights.AttendanceTrendView.as_view(), name="insights-attendance-trend"),
    path("insights/corrections", insights.CorrectionsView.as_view(), name="insights-corrections"),
    path("insights/coverage", insights.CoverageView.as_view(), name="insights-coverage"),
    path("insights/engagement", insights.EngagementView.as_view(), name="insights-engagement"),
]
