"""Which networks this release offers.

The first public release ships Threads only. VK, the Telegram channel and Instagram stay in the code, switched off:
to bring one back, add it to RELEASE. Life OS (AUTOPOSTER_LIFEOS=1) and development (AUTOPOSTER_ALL_NETWORKS=1)
keep all four.
"""

import os

ALL = ("threads", "vk", "telegram", "instagram")
RELEASE = ("threads",)


def enabled():
    if os.environ.get("AUTOPOSTER_LIFEOS") == "1" or os.environ.get("AUTOPOSTER_ALL_NETWORKS") == "1":
        return ALL
    return RELEASE


def hidden(network):
    return network in ALL and network not in enabled()


def not_in_release(network):
    return f"not in this release: {network}; Autoposter publishes to {', '.join(enabled())} only"
