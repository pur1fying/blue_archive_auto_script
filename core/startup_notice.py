"""Close-button detection for Global startup news.

Positions use BAAS's 1280x720 reference space; Baas_thread.click applies
screen scaling. Prefer the overlay's own X to its obscured background icons.
"""


def find_global_news_close(baas):
    """Locate the announcement's X in reference coordinates, not its backdrop.

    Restrict search to the top-right corner and use a high-confidence template.
    The caller must limit this to contexts already handling startup news.
    """
    if baas.server != "Global":
        return None
    from core import image, position
    template = position.image_dic.get(baas.identifier, {}).get("main_page_news-close")
    if template is None:
        return None
    point = image.search_in_area(baas, "main_page_news-close", (1120, 0, 1280, 100),
                                 threshold=0.92, rgb_diff=20)
    if point is False:
        return None
    height, width = template.shape[:2]
    return (point[0] + width // 2, point[1] + height // 2)
