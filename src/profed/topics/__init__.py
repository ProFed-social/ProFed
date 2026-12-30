# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics import (account_resolution_topic,
                           accounts_topic,
                           activities_topic,
                           bookmarks_topic,
                           deliverable_activities_topic,
                           deliveries_topic,
                           followers_topic,
                           incoming_activities_topic,
                           instance_topic,
                           known_accounts_topic,
                           known_server_resolution_topic,
                           known_servers_topic,
                           link_preview_resolution_topic,
                           link_previews_topic,
                           local_delivery_topic,
                           me_link_resolution_topic,
                           me_links_topic,
                           media_topic,
                           oauth_apps_topic,
                           oauth_codes_topic,
                           oauth_tokens_topic,
                           oidc_provider_topic,
                           organization_actors_topic,
                           organizations_topic,
                           person_topic,
                           preferences_topic,
                           raw_activities_topic,
                           reactions_resolution_topic,
                           remote_actors_topic,
                           remote_outbox_resolution_topic,
                           resolution_topic,
                           resolved_activities_topic,
                           statuses_topic,
                           timeline_topic,
                           unknown_actors_topic,
                           users_topic)


account_resolution = account_resolution_topic.topic
accounts = accounts_topic.topic
activities = activities_topic.topic
bookmarks = bookmarks_topic.topic
deliverable_activities = deliverable_activities_topic.topic
deliveries = deliveries_topic.topic
followers = followers_topic.topic
incoming_activities = incoming_activities_topic.topic
instance = instance_topic.topic
known_accounts = known_accounts_topic.topic
known_server_resolution = known_server_resolution_topic.topic
known_servers = known_servers_topic.topic
link_preview_resolution = link_preview_resolution_topic.topic
link_previews = link_previews_topic.topic
local_delivery = local_delivery_topic.topic
me_link_resolution = me_link_resolution_topic.topic
me_links = me_links_topic.topic
media = media_topic.topic
oauth_apps = oauth_apps_topic.topic
oauth_codes = oauth_codes_topic.topic
oauth_tokens = oauth_tokens_topic.topic
oidc_provider = oidc_provider_topic.topic
organization_actors = organization_actors_topic.topic
organizations = organizations_topic.topic
person = person_topic.topic
preferences = preferences_topic.topic
raw_activities = raw_activities_topic.topic
reactions_resolution = reactions_resolution_topic.topic
remote_actors = remote_actors_topic.topic
remote_outbox_resolution = remote_outbox_resolution_topic.topic
resolution = resolution_topic.topic
resolved_activities = resolved_activities_topic.topic
statuses = statuses_topic.topic
timeline = timeline_topic.topic
unknown_actors = unknown_actors_topic.topic
users = users_topic.topic


def names():
    return [account_resolution["name"],
            accounts["name"],
            activities["name"],
            bookmarks["name"],
            deliverable_activities["name"],
            deliveries["name"],
            followers["name"],
            incoming_activities["name"],
            instance["name"],
            known_accounts["name"],
            known_server_resolution["name"],
            known_servers["name"],
            link_preview_resolution["name"],
            link_previews["name"],
            local_delivery["name"],
            me_link_resolution["name"],
            me_links["name"],
            media["name"],
            oauth_apps["name"],
            oauth_codes["name"],
            oauth_tokens["name"],
            oidc_provider["name"],
            organization_actors["name"],
            organizations["name"],
            person["name"],
            preferences["name"],
            raw_activities["name"],
            reactions_resolution["name"],
            remote_actors["name"],
            remote_outbox_resolution["name"],
            resolution["name"],
            resolved_activities["name"],
            statuses["name"],
            timeline["name"],
            unknown_actors["name"],
            users["name"]]

