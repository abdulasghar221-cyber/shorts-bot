"""The split layout is only for a webcam over gameplay, never for one camera filling the screen."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import reframe

W, H = 1920, 1080


def scene(cx, fw, box=None, extra=()):
    face = (cx * W - fw * W / 2, 400, fw * W, fw * W * 1.2, 0.9)
    return ({"W": W, "H": H, "face_x": cx * W, "face_y": 460, "face_w": fw * W, "cam_box": box},
            [[face, *extra]] * 16)


other = (0.45 * W, 500, 0.04 * W, 90, 0.9)  # a face in the game or on a web page
assert reframe._one_camera(*scene(0.56, 0.107)), "one camera, person in the middle"
assert reframe._one_camera(*scene(0.48, 0.097, (380, 240, 1130, 850))), "false border found in the room"
assert not reframe._one_camera(*scene(0.10, 0.053)), "webcam on the left, no border"
assert not reframe._one_camera(*scene(0.89, 0.053)), "webcam on the right, no border"
assert not reframe._one_camera(*scene(0.86, 0.043, (1540, 100, 1760, 300), (other,))), "game face, real webcam"
assert reframe._people_span([[(400, 0, 180, 200, .9), (1300, 0, 180, 200, .9)]] * 16, 180, W, H), "two people"
assert reframe._people_span([[(900, 0, 180, 200, .9)]] * 16, 180, W, H) is None, "one person fits a 9:16 crop"
g = reframe.build({"W": W, "H": H, "mode": "face", "face_x": 1300, "span": (300, 1600)}, 1440, 2560, 30, [], None)
assert g["mode"] == "wide"
cam = {"W": W, "H": H, "mode": "stack", "face_x": 1700, "face_y": 300, "face_w": 150, "cam_box": None}
g = reframe.build(cam, 1440, 2560, 30, [], {"box": (800, 950, 1500, 1010)})
assert g["mode"] == "wide", "their captions would be cut by the gameplay panel"
g = reframe.build(cam, 1440, 2560, 30, [], {"box": (600, 950, 1000, 1010)})
assert g["mode"] == "stack_tight", "their captions fit"
print("split layout OK")

from clipper import burned

# word sets measured on real clips
assert burned.is_page({"twitch", "following", "watch", "live", "search", "save", "bits", "chat", "browse"})
assert burned.is_page({"about", "live", "bits", "chat", "followers"})
assert not burned.is_page({"chat", "search", "live", "watch"}), "Discord or chess.com open"
assert not burned.is_page({"subs"}), "sub counter overlay"
print("page check OK")

from clipper import safety

assert safety.thirsty_title("SPIDERMAN SUIT AT 5k VIEWER..!cam2 !gooner !s")
for fine in ("jynxzi cooks at chess", "keira fighting", "Goonies movie night", "GO TO YOUR ROOM!", "This is actually insane"):
    assert not safety.thirsty_title(fine), fine
# 31 Dec 2026: this one got through, the list did not know the slang
assert safety.clip_problem("two henchmen gooning together. Just goon, double goon job. A goon job? Yeah.")
for fine in ("the goons are on the edge of the map", "he is edging closer to the lava", "two goons, get them, push him off the edge"):
    assert not safety.clip_problem(fine), fine
print("title check OK")

from clipper import nsfw

# chest share of the picture in 8 frames of real preview Shorts
assert nsfw.chest_time([.12, .05, .06, .12, .09, .09, .12, .12]) >= nsfw.CHEST_TIME, "cleavage clip"
assert nsfw.chest_time([.04, 0, 0, 0, 0, .04, 0, .04]) < nsfw.CHEST_TIME, "woman in a t shirt"
assert nsfw.chest_time([.08, .06, 0, 0, 0, 0, 0, 0]) < nsfw.CHEST_TIME, "couple hugging"
assert nsfw.chest_time([]) == 0
print("chest check OK")
