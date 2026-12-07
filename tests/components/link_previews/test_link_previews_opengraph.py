# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from bs4 import BeautifulSoup
from profed.components.link_previews import opengraph


PAGE = "https://archive.example/details/x"


def soup(*tags: str):
    return BeautifulSoup("".join(tags), "html.parser")


def a_tag(name: str, content: str) -> str:
    return f'<meta property="og:{name}" content="{content}">'


def test_the_usual_tags_become_a_card(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"),
                                    a_tag("description", "Text"),
                                    a_tag("site_name", "Archive"),
                                    a_tag("image", "https://archive.example/bild.jpg")),
                               PAGE)

    assert card is not None
    assert (card["version"], card["type"], card["url"]) == ("1.0", "link", PAGE)
    assert (card["title"], card["description"]) == ("Titel", "Text")
    assert (card["provider_name"], card["thumbnail_url"]) == ("Archive", "https://archive.example/bild.jpg")


def test_a_relative_image_is_resolved_against_the_page(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"), a_tag("image", "/bild.jpg")), PAGE)

    assert card is not None and card["thumbnail_url"] == "https://archive.example/bild.jpg"


def test_the_host_stands_in_for_a_missing_site_name(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel")), PAGE)

    assert card is not None and card["provider_name"] == "archive.example"


def test_image_dimensions_become_numbers(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"),
                                    a_tag("image", "/b.jpg"),
                                    a_tag("image:width", "800"),
                                    a_tag("image:height", "600")),
                               PAGE)

    assert card is not None and (card["thumbnail_width"], card["thumbnail_height"]) == (800, 600)


def test_a_dimension_that_is_not_a_number_is_left_out(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"), a_tag("image:width", "breit")), PAGE)

    assert card is not None and "thumbnail_width" not in card


def test_a_player_becomes_an_embeddable_source(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"),
                                    a_tag("video", "https://archive.example/player"),
                                    a_tag("video:type", "text/html"),
                                    a_tag("video:width", "640")),
                               PAGE)

    assert card is not None
    assert (card["type"], card["html_src"], card["width"]) == ("video", "https://archive.example/player", 640)
    assert "video_url" not in card


def test_a_media_file_is_kept_apart_from_a_player(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"),
                                    a_tag("video", "https://archive.example/film.mp4"),
                                    a_tag("video:type", "video/mp4")),
                               PAGE)

    assert card is not None
    assert (card["type"], card["video_url"], card["video_type"]) == ("video",
                                                                     "https://archive.example/film.mp4",
                                                                     "video/mp4")
    assert "html_src" not in card


def test_a_player_on_a_foreign_host_is_dropped(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"),
                                    a_tag("video", "https://evil.test/player"),
                                    a_tag("video:type", "text/html")),
                               PAGE)

    assert card is not None and "html_src" not in card and card["type"] == "link"


def test_the_canonical_url_is_kept_beside_the_url_we_read(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"), a_tag("url", "https://archive.example/x")), PAGE)

    assert card is not None
    assert (card["url"], card["canonical_url"]) == (PAGE, "https://archive.example/x")


def test_the_name_attribute_is_read_like_the_property(component):
    card = opengraph.card_from(soup('<meta name="og:title" content="Titel">'), PAGE)

    assert card is not None and card["title"] == "Titel"


def test_a_page_without_open_graph_has_no_card(component):
    assert opengraph.card_from(soup("<title>Nur ein Titel</title>"), PAGE) is None
    assert opengraph.card_from(soup(a_tag("image", "/b.jpg")), PAGE) is None


def test_the_favicon_of_the_page_comes_along(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel"), '<link rel="icon" href="/favicon.ico">'), PAGE)

    assert card is not None
    assert card["icon_url"] == "https://archive.example/favicon.ico"


def test_a_page_without_a_favicon_carries_none(component):
    card = opengraph.card_from(soup(a_tag("title", "Titel")), PAGE)

    assert card is not None
    assert "icon_url" not in card

