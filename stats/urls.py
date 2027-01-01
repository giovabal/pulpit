from django.urls import path

from . import views

urlpatterns = [
    path("data/messages_history/", views.MessagesHistoryDataView.as_view(), name="messages-history-data"),
    path(
        "data/active_channels_history/",
        views.ActiveChannelsHistoryDataView.as_view(),
        name="active-channels-history-data",
    ),
    path(
        "data/channel/<int:pk>/messages_history/",
        views.ChannelMessagesHistoryView.as_view(),
        name="channel-messages-history",
    ),
    path(
        "data/channel/<int:pk>/views_history/",
        views.ChannelViewsHistoryView.as_view(),
        name="channel-views-history",
    ),
    path(
        "data/channel/<int:pk>/forwards_history/",
        views.ChannelForwardsHistoryView.as_view(),
        name="channel-forwards-history",
    ),
    path(
        "data/channel/<int:pk>/forwards_received_history/",
        views.ChannelForwardsReceivedHistoryView.as_view(),
        name="channel-forwards-received-history",
    ),
    path("data/forwards_history/", views.ForwardsHistoryDataView.as_view(), name="forwards-history-data"),
    path(
        "data/channel_turnover_history/",
        views.PanelView.as_view(url_name="channel-turnover-history-data"),
        name="channel-turnover-history-data",
    ),
    path(
        "data/messages_per_channel_history/",
        views.PanelView.as_view(url_name="messages-per-channel-history-data"),
        name="messages-per-channel-history-data",
    ),
    path(
        "data/post_kinds_history/",
        views.PanelView.as_view(url_name="post-kinds-history-data"),
        name="post-kinds-history-data",
    ),
    path(
        "data/views_concentration_history/",
        views.PanelView.as_view(url_name="views-concentration-history-data"),
        name="views-concentration-history-data",
    ),
    path(
        "data/share_rate_history/",
        views.PanelView.as_view(url_name="share-rate-history-data"),
        name="share-rate-history-data",
    ),
    path("data/provisional_months/", views.ProvisionalMonthsDataView.as_view(), name="provisional-months-data"),
    path("data/views_history/", views.ViewsHistoryDataView.as_view(), name="views-history-data"),
    path("data/reactions_history/", views.ReactionsHistoryDataView.as_view(), name="reactions-history-data"),
    path(
        "data/avg_involvement_history/",
        views.AvgInvolvementHistoryDataView.as_view(),
        name="avg-involvement-history-data",
    ),
    path(
        "data/own_forwarded_views_history/",
        views.OwnForwardedViewsHistoryDataView.as_view(),
        name="own-forwarded-views-history-data",
    ),
    path(
        "data/reaction_rate_history/",
        views.ReactionRateHistoryDataView.as_view(),
        name="reaction-rate-history-data",
    ),
    path(
        "data/channel/<int:pk>/avg_involvement_history/",
        views.ChannelAvgInvolvementHistoryView.as_view(),
        name="channel-avg-involvement-history",
    ),
    path(
        "data/channel/<int:pk>/own_forwarded_views_history/",
        views.ChannelOwnForwardedViewsHistoryView.as_view(),
        name="channel-own-forwarded-views-history",
    ),
    path(
        "data/channel/<int:pk>/reaction_rate_history/",
        views.ChannelReactionRateHistoryView.as_view(),
        name="channel-reaction-rate-history",
    ),
    path(
        "data/channel/<int:pk>/cross_refs/",
        views.ChannelCrossRefsView.as_view(),
        name="channel-cross-refs",
    ),
    path(
        "data/channel/<int:pk>/contact_info/",
        views.ChannelContactInfoView.as_view(),
        name="channel-contact-info",
    ),
    path(
        "data/channel/<int:pk>/reactions_history/",
        views.ChannelReactionsHistoryView.as_view(),
        name="channel-reactions-history",
    ),
]
