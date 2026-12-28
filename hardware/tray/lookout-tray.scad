// Lookout board radio tray
//
// One base that carries the Raspberry Pi case and the powered USB hub as a
// single unit you can pick up and move, so the dongles' antennas cannot tip
// the hub over, with somewhere for every cable to go.
//
// Layout, seen from above (Y runs front to back, X left to right):
//
//      back  +---------------------------------------+
//            |   cable bay: cleat posts, tie slots   |
//            |  [Pi: USB/Ethernet end] [hub: cable end]
//            |  [  Pi case   ] trough [  hub in a   ]|
//            |  [  (ports    ]  for   [  pocket,    ]|
//            |  [  face the  ] cords  [  dongles    ]|
//            |  [   trough)  ]        [  standing   ]|
//     front  +---------------------------------------+
//
// The Pi's power and HDMI face the trough; the hub's captive host cable and
// its power jack leave its back end, which the pocket leaves open above a
// low sill, into the bay, where the host cable wraps a cleat to shed its
// slack before it enters the Pi's USB port from behind.
// Every cord leaves the tray through the tie slots on the back edge.
//
// Units are mm. The hub and Pi case sizes under "Measured" are from our own
// parts, to the nearest 1/16 in; the dongle sizes are still retailer figures
// and only matter with the collar on. README.md says what to check.

/* [Part] */
// What to render. "assembly" previews everything with stand-ins for the hub, dongles, antennas and Pi.
// "tray" is the one-piece print; "base", "hub_cradle" and "pi_fence" are the three-part print.
part = "assembly"; // [assembly, tray, base, hub_cradle, pi_fence, collar, template]

/* [Measured: USB hub (Atolla CH-204U3, 4 ports)] */
hub_len = 109.5;          // long side; runs front to back on the tray (4 5/16 in)
hub_w = 44.5;             // short side (1 3/4 in)
hub_h = 24;               // height when lying flat with the ports facing up (15/16 in)
hub_ports = 4;            // USB-A ports in the row
hub_port_pitch = 22;      // port centre to port centre
hub_port_first = 21;      // centre of port 1 from the hub's cable end
hub_port_y = 12;          // centre of the port row from the hub's long edge nearest the ports (that edge faces outward)
hub_port_wide_along = true; // the wide side of each USB-A socket runs along the hub
cable_end_sill = 5;       // the end walls keep only this much height across the middle, under the power jack and the host cable
cable_end_stub = 4;       // and this much full-height wall at each corner; the rest of the end is open for the plugs

/* [Measure these: SDR dongle (Nooelec NESDR SMArt v5 as listed)] */
dongle_w = 17;            // body width, across the wide side of the USB plug
dongle_t = 14.5;          // body thickness
dongle_len = 59;          // body length, plug shoulder to the SMA end
dongle_shoulder = 2;      // bottom of the body above the hub face when plugged in

/* [Measured: Pi case (CanaKit Pi 4 premium case)] */
pi_len = 94;              // long side; runs front to back, USB and Ethernet end at the back (3 11/16 in)
pi_w = 62;                // short side; the power and HDMI side faces the trough (2 7/16 in)
pi_h = 32;                // (1 1/4 in)

/* [Tray] */
one_piece = false;        // what the assembly preview shows: true, the frame and brackets grown out of the plate; false, three screwed parts. Both export regardless.
base_t = 6;               // plate thickness; 6 mm plywood or 1/4 in acrylic if not printed
edge = 20;                // equal border on the left, right and front; the back has the cable bay instead
corner_r = 12;
trough_w = 32;            // between the Pi and the hub: room for the Pi's USB-C plug and its bend (20 fits a right-angle plug)
bay_d = 38;               // cable bay behind the Pi and the hub (behind the cradle's back tabs)
collar_grip = 30;         // underside of the collar above the bottom of the dongle body
collar_t = 6;
wall = 3;
clr = 1;                  // pocket clearance per side
tower = 8;                // end towers that carry the collar
pocket_h = 20;            // pocket wall height; keep it below hub_h so the button stays reachable
screw_d = 3.6;            // pilot hole for an M4 self-tapping screw into plastic
bolt_d = 4.4;             // M4 clearance through the base
fence_h = 8;              // Pi corner bracket height
fence_leg = 12;           // Pi corner bracket leg length; short so no port is covered
collar = false;           // true adds a collar 30 mm up the dongle bodies on two end towers; false is the plain pocket, like the Pi
outer_wall = true;        // with the collar: carry it on a full-height outer wall as well as the towers; false: towers only
fan_mount = true;         // 40 mm fan opening in the outer wall (needs collar and outer_wall), blowing across the dongles toward the trough
fan_size = 40;
fan_hole_spacing = 32;
fan_opening = 38;
cleat = true;             // two posts in the bay to wrap the hub's spare cable round
cleat_gap = 60;           // post centre to post centre
cleat_h = 24;

/* [Engravings] */
decor = true;             // the mark, the title, the rings, the credit and the wall text; false for a plain tray
title_text = "LOOKOUT";   // the wordmark from docs/images/banner.svg: bold capitals, tracked wide
title_spacing = 1.2;
name_text = "Tim Dietrich  ·  2026";                   // engraved at the right end of the front border
credit_text = "github.com/el-timm/lookout-board";     // engraved along the right border
under_text = ["Tim Dietrich  ·  2026", "github.com/el-timm/lookout-board"]; // underside, mirrored, under the bay
wall_text = "1090  ·  457.9375  ·  162 MHz";          // engraved on the cradle's outer wall; "" for none
rings = true;             // radar range rings centred on the hub, engraved across the free plate
ring_step = 20;
ring_w = 1.2;
decor_depth = 0.8;        // engraving depth: four 0.2 mm layers, deep enough to read by shadow in one colour
emboss_h = 1.0;           // relief height: five layers
mark_d = 16;              // the mark's diameter on the front border
title_size = 8;
title_font = "Liberation Sans:style=Bold";  // bundled with OpenSCAD, so the file renders the same everywhere
mono_font = "Liberation Mono:style=Bold";

/* [Stand-ins shown in the assembly] */
dongles_at = [1, 2, 4];   // ports in use, counted from the cable end
antenna_len = 200;

/* [Hidden] */
$fn = 48;
eps = 0.01;
tab = 10;                 // screw tab size in the three-part build
op = one_piece || part == "tray"; // one piece for the tray part, otherwise as the switch says
tabk = op ? 0 : tab;      // room the tabs take on the plate

// ---------------------------------------------------------------- derived
// cradle, local frame: x across the hub (0 = trough side), y along it (0 = front)
tw = collar ? tower : 0;                           // end towers exist only to carry a collar
cr_w = hub_w + 2 * (clr + wall);
cr_len = hub_len + 2 * (clr + wall + tw);
frame_h = collar ? hub_h + dongle_shoulder + collar_grip : pocket_h; // towers (and outer wall); the collar sits on top
has_wall = collar && outer_wall;
hub_x0 = wall + clr;                               // hub's trough-side edge
hub_y0 = tw + wall + clr;                          // hub's front end
hole_x = hub_x0 + hub_w - hub_port_y;              // port row centre
hole_lx = (hub_port_wide_along ? dongle_t : dongle_w) + 1;  // hole size across the hub
hole_ly = (hub_port_wide_along ? dongle_w : dongle_t) + 1;  // hole size along the hub
web = hub_port_pitch - hole_ly;                    // plastic left between neighbouring holes
collar_x0 = hole_x - hole_lx / 2 - 4;              // collar plate, trough-side edge
collar_depth = cr_w - collar_x0;
function port_y(i) = hub_y0 + hub_len - hub_port_first - (i - 1) * hub_port_pitch; // port 1 nearest the cable (back) end

cradle_tabs = [[tab / 2, -tab / 2], [cr_w - tab / 2, -tab / 2],
               [tab / 2, cr_len + tab / 2], [cr_w - tab / 2, cr_len + tab / 2]];
collar_screws = [[cr_w - 6, tw / 2], [collar_x0 + 6, tw / 2],
                 [cr_w - 6, cr_len - tw / 2], [collar_x0 + 6, cr_len - tw / 2]];

// layout on the base
fence_wall = 2.5;
fence_clr = 0.75;
pi_x0 = edge + fence_wall + fence_clr;            // Pi body
pi_y0 = edge + tab + fence_wall + fence_clr;      // the front screw tabs end at the border, like the sides
cradle_x0 = pi_x0 + pi_w + fence_clr + fence_wall + trough_w;
cradle_y0 = edge + tab;
base_len = cradle_x0 + cr_w + edge;
base_w = cradle_y0 + cr_len + bay_d;
trough_cx = pi_x0 + pi_w + fence_clr + fence_wall + trough_w / 2;

// Pi fence corners: [corner x, corner y, inward sign x, inward sign y], base-local
pi_cx = [pi_x0 - fence_clr, pi_x0 + pi_w + fence_clr];
pi_cy = [pi_y0 - fence_clr, pi_y0 + pi_len + fence_clr];
fence_corners = [[pi_cx[0], pi_cy[0], 1, 1], [pi_cx[1], pi_cy[0], -1, 1],
                 [pi_cx[0], pi_cy[1], 1, -1], [pi_cx[1], pi_cy[1], -1, -1]];
function fence_tab_centre(c) = [c[0] + c[2] * (tab / 2 - fence_wall), c[1] - c[3] * (fence_wall + tab / 2)];

// ---------------------------------------------------------------- helpers
module box(a, b) { // cube between two corners in any order
    lo = [min(a[0], b[0]), min(a[1], b[1]), min(a[2], b[2])];
    hi = [max(a[0], b[0]), max(a[1], b[1]), max(a[2], b[2])];
    translate(lo) cube(hi - lo);
}

module rrect(l, w, h, r) {
    hull() for (x = [r, l - r], y = [r, w - r]) translate([x, y, 0]) cylinder(r = r, h = h);
}

module slot(l, w, h) { // along Y, centred
    hull() for (y = [-(l - w) / 2, (l - w) / 2]) translate([0, y, 0]) cylinder(d = w, h = h);
}

module csk_from_below(d, t) { // through hole with a countersink on the underside
    translate([0, 0, -eps]) cylinder(d = d, h = t + 2 * eps);
    translate([0, 0, -eps]) cylinder(d1 = d * 2, d2 = d, h = d / 2 + eps);
}

module pilot(d, h) { translate([0, 0, -eps]) cylinder(d = d, h = h + 2 * eps); }

// ---------------------------------------------------------------- decoration
// The board's mark (board/static/brand/mark.svg): a radar scope. Ring, faint inner
// ring, a sweep to the upper right, a dot at the centre. Drawn in 2D at diameter d.
module mark_2d(d) {
    s = d / 64;
    ring(24 * s, max(4 * s, 0.9));
    ring(12 * s, max(2 * s, 0.9));
    hull() { circle(r = max(2.25 * s, 0.5)); translate([17 * s, 17 * s]) circle(r = max(2.25 * s, 0.5)); }
    circle(r = 4 * s);
}

module ring(r, w) { difference() { circle(r = r + w / 2); circle(r = r - w / 2); } }

module etext(t, size, font, halign = "center", spacing = 1.05) { text(t, size = size, font = font, halign = halign, valign = "center", spacing = spacing); }

// range rings and bearing lines around the hub, kept off the mounting footprints, the front border and the posts
module rings_2d() {
    cx = cradle_x0 + cr_w / 2; cy = cradle_y0 + cr_len / 2;
    difference() {
        intersection() {
            offset(r = -2) rrect_2d(base_len, base_w, corner_r);
            translate([cx, cy]) union() {
                for (r = [ring_step * 1.5 : ring_step : base_len + base_w]) ring(r, ring_w);
                for (a = [0 : 45 : 359]) rotate(a) translate([ring_step * 1.5, -ring_w / 3]) square([base_len + base_w, ring_w * 2 / 3]);
            }
        }
        translate([pi_cx[0] - fence_wall - 1, pi_cy[0] - fence_wall - tabk - 1]) square([pi_cx[1] - pi_cx[0] + 2 * fence_wall + 2, pi_cy[1] - pi_cy[0] + 2 * (fence_wall + tabk) + 2]);
        translate([cradle_x0 - 1, cradle_y0 - tabk - 1]) square([cr_w + 2, cr_len + 2 * tabk + 2]);
        translate([-1, -1]) square([base_len + 2, edge + 1]);                             // the front border: mark, title, name
        translate([base_len - edge - 1, base_w / 2 - 66]) square([edge + 2, 132]);         // the credit
        if (cleat) for (x = [-1, 1]) translate([base_len / 2 + x * cleat_gap / 2, base_w - 20]) circle(r = 10);
    }
}

module rrect_2d(l, w, r) { hull() for (x = [r, l - r], y = [r, w - r]) translate([x, y]) circle(r = r); }

// raised: the mark and the title on the front border
module plate_relief() {
    translate([edge - 2 + mark_d / 2, edge / 2, 0]) linear_extrude(emboss_h) mark_2d(mark_d);
    translate([edge - 2 + mark_d + 6, edge / 2, 0]) linear_extrude(emboss_h) etext(title_text, title_size, title_font, "left", title_spacing);
}

// sunk: the credit on the front border, the rings, and the mirrored attribution underneath
module plate_engraving() {
    // the name and year at the right end of the front border
    translate([base_len - edge / 2, edge / 2, base_t - decor_depth]) linear_extrude(decor_depth + eps) etext(name_text, 4, mono_font, "right");
    // the credit runs up the right border, reading from the front
    translate([base_len - edge / 2, base_w / 2, base_t - decor_depth]) rotate(90) linear_extrude(decor_depth + eps) etext(credit_text, 4.2, mono_font);
    if (rings) translate([0, 0, base_t - decor_depth]) linear_extrude(decor_depth + eps) rings_2d();
    // under the cable bay, between the back screw holes and the feet, where nothing crosses the lines
    for (i = [0 : len(under_text) - 1])
        translate([base_len / 2, base_w - 21 + (len(under_text) / 2 - 0.5 - i) * 8, -eps]) mirror([0, 1, 0])
            linear_extrude(decor_depth + eps) etext(under_text[i], 5, mono_font);
}

// ---------------------------------------------------------------- hub cradle (frame, no floor; the hub sits on the base)
module hub_cradle() {
    difference() {
        union() {
            // end towers, full height, only when there is a collar to carry
            if (tw > 0) {
                box([0, 0, 0], [cr_w, tw, frame_h]);
                box([0, cr_len - tw, 0], [cr_w, cr_len, frame_h]);
            }
            // outer wall: full height when it carries the collar, otherwise a pocket wall like the trough side
            box([cr_w - wall, 0, 0], [cr_w, cr_len, has_wall ? frame_h : pocket_h]);
            // pocket walls: trough side and both ends
            box([0, 0, 0], [wall, cr_len, pocket_h]);
            box([0, tw, 0], [cr_w, tw + wall, pocket_h]);
            box([0, cr_len - tw - wall, 0], [cr_w, cr_len - tw, pocket_h]);
            // screw tabs, three-part build only
            if (!op) for (c = cradle_tabs) translate([c[0] - tab / 2, c[1] - tab / 2, 0]) cube([tab, tab, 4]);
        }
        // the pocket itself
        box([hub_x0 - clr, hub_y0 - clr, -eps], [hub_x0 + hub_w + clr, hub_y0 + hub_len + clr, frame_h + eps]);
        // both ends open above a low sill, between corner stubs, so the power jack and the host cable
        // can sit anywhere across the end face (the hub can go in either way round)
        for (y = [-eps, cr_len - tw - wall - eps])
            box([wall + cable_end_stub, y, cable_end_sill],
                [cr_w - wall - cable_end_stub, y + tw + wall + 2 * eps, pocket_h + eps]);
        // finger notch in the trough-side wall, to lift the hub out
        box([-eps, cr_len / 2 - 20, 8], [wall + eps, cr_len / 2 + 20, pocket_h + eps]);
        // screw holes
        if (!op) for (c = cradle_tabs) translate([c[0], c[1], 0]) pilot(bolt_d, 4);
        if (collar) for (c = collar_screws) translate([c[0], c[1], frame_h - 12]) pilot(screw_d, 12);
        // the bands, engraved along the outer face (not with the fan wall, where the opening sits)
        if (decor && wall_text != "" && !has_wall)
            translate([cr_w - decor_depth, cr_len / 2, pocket_h / 2]) rotate([90, 0, 90]) linear_extrude(decor_depth + eps) etext(wall_text, 6, mono_font);
        // fan opening through the outer wall, centred on the dongle row, as high as the wall allows
        if (has_wall && fan_mount) translate([cr_w - wall - eps, cr_len / 2, max(fan_size / 2 + 2, frame_h - fan_size / 2 - 2)]) rotate([0, 90, 0]) {
            cylinder(d = fan_opening, h = wall + 2 * eps);
            for (a = [-1, 1], b = [-1, 1]) translate([a * fan_hole_spacing / 2, b * fan_hole_spacing / 2, 0]) cylinder(d = screw_d, h = wall + 2 * eps);
        }
    }
}

// ---------------------------------------------------------------- collar (screws onto the towers)
module collar() {
    difference() {
        translate([collar_x0, 0, 0]) cube([collar_depth, cr_len, collar_t]);
        if (web >= 1.6) {
            for (i = [1 : hub_ports]) translate([hole_x, port_y(i), 0]) dongle_hole();
        } else {
            // the webs between holes would be too thin to print: one slot for the whole row
            hull() for (i = [1, hub_ports]) translate([hole_x, port_y(i), 0]) dongle_hole();
        }
        for (c = collar_screws) translate([c[0], c[1], 0]) csk_from_below(bolt_d, collar_t);
    }
}

module dongle_hole() {
    translate([-hole_lx / 2, -hole_ly / 2, -eps]) cube([hole_lx, hole_ly, collar_t + 2 * eps]);
    // 1 mm lead-in chamfer on top
    translate([0, 0, collar_t - 1]) hull() {
        translate([-hole_lx / 2, -hole_ly / 2, 0]) cube([hole_lx, hole_ly, eps]);
        translate([-hole_lx / 2 - 1, -hole_ly / 2 - 1, 1]) cube([hole_lx + 2, hole_ly + 2, eps]);
    }
}

// ---------------------------------------------------------------- Pi fence: four corner brackets, tabs to the front and back
module fence_bracket(c) {
    cx = c[0]; cy = c[1]; sx = c[2]; sy = c[3];
    difference() {
        union() {
            box([cx - sx * fence_wall, cy - sy * fence_wall, 0], [cx + sx * fence_leg, cy, fence_h]);
            box([cx - sx * fence_wall, cy - sy * fence_wall, 0], [cx, cy + sy * fence_leg, fence_h]);
            if (!op) box([cx - sx * fence_wall, cy - sy * fence_wall, 0], [cx + sx * (tab - fence_wall), cy - sy * (fence_wall + tab), 4]);
        }
        t = fence_tab_centre(c);
        if (!op) translate([t[0], t[1], 0]) pilot(bolt_d, 4);
    }
}

module pi_fence() { for (c = fence_corners) fence_bracket(c); }

// ---------------------------------------------------------------- base plate
module base() {
    difference() {
        union() {
            rrect(base_len, base_w, base_t, corner_r);
            if (cleat) for (x = [-1, 1]) translate([base_len / 2 + x * cleat_gap / 2, base_w - 20, base_t]) cleat_post();
            if (decor) translate([0, 0, base_t]) plate_relief();
            // one piece: the frame and the brackets grow out of the plate
            if (op) translate([0, 0, base_t]) { translate([cradle_x0, cradle_y0, 0]) hub_cradle(); pi_fence(); }
        }
        if (decor) plate_engraving();
        // three parts: cradle and fence screw holes, countersunk from below
        if (!op) {
            for (c = cradle_tabs) translate([cradle_x0 + c[0], cradle_y0 + c[1], 0]) csk_from_below(bolt_d, base_t);
            for (c = fence_corners) { t = fence_tab_centre(c); translate([t[0], t[1], 0]) csk_from_below(bolt_d, base_t); }
        }
        // Velcro strap slots across the Pi (25 mm strap), outboard of the case on both long sides
        for (y = [pi_y0 + pi_len * 0.3, pi_y0 + pi_len * 0.7], x = [edge / 2, trough_cx])
            translate([x, y, -eps]) slot(28, 4, base_t + 2 * eps);
        // tie slots in the trough floor for the Pi's power cord
        for (y = [pi_y0 + 15, pi_y0 + pi_len - 10]) for (x = [-1, 1])
            translate([trough_cx + x * 8, y, -eps]) slot(12, 4, base_t + 2 * eps);
        // tie slots on the back edge: everything leaving the tray goes through here as one bundle
        for (x = [-1, 1]) translate([base_len / 2 + x * 14, base_w - 7, -eps]) rotate(90) slot(12, 4, base_t + 2 * eps);
        // recesses for stick-on rubber feet
        for (x = [12, base_len - 12], y = [12, base_w - 12])
            translate([x, y, -eps]) cylinder(d = 13, h = 1.5 + eps);
    }
}

module cleat_post() { // a round post with a lip on top so wraps cannot ride off
    cylinder(d = 10, h = cleat_h - 3);
    translate([0, 0, cleat_h - 3]) cylinder(d1 = 10, d2 = 14, h = 2);
    translate([0, 0, cleat_h - 1]) cylinder(d = 14, h = 1);
}

// ---------------------------------------------------------------- stand-ins for the preview
module hub_standin() {
    color("DimGray") cube([hub_w, hub_len, hub_h]);
    for (i = [1 : hub_ports])
        color("Black") translate([hub_w - hub_port_y, hub_len - hub_port_first - (i - 1) * hub_port_pitch, hub_h - 1])
            translate(-[hole_lx - 1, hole_ly - 1, 0] / 2) cube([hole_lx - 1, hole_ly - 1, 1.1]);
}

module dongle_standin() {
    color("Silver") translate([-(hole_lx - 1) / 2, -(hole_ly - 1) / 2, dongle_shoulder]) cube([hole_lx - 1, hole_ly - 1, dongle_len]);
    color("Gold") translate([0, 0, dongle_shoulder + dongle_len]) cylinder(d = 6, h = 8);
    color("Black") translate([0, 0, dongle_shoulder + dongle_len + 8]) cylinder(d = 8, h = antenna_len);
}

module assembly() {
    color("SlateGray") base();
    translate([cradle_x0, cradle_y0, base_t]) {
        if (!op) color("DarkOrange") hub_cradle();
        if (collar) color("Orange") translate([0, 0, frame_h]) collar();
        translate([hub_x0, hub_y0, 0]) hub_standin();
        for (i = dongles_at) translate([hole_x, port_y(i), hub_h]) dongle_standin();
    }
    if (!op) color("DarkOrange") translate([0, 0, base_t]) pi_fence();
    color("DarkRed", 0.6) translate([pi_x0, pi_y0, base_t]) cube([pi_w, pi_len, pi_h]);
}

// ---------------------------------------------------------------- dispatch
if (part == "assembly") assembly();
else if (part == "tray" || part == "base") base();
else if (part == "hub_cradle") hub_cradle();
else if (part == "collar") collar();
else if (part == "pi_fence") pi_fence();
else if (part == "template") projection(cut = true) translate([0, 0, -base_t / 2]) base();

echo(str("base plate ", base_len, " x ", base_w, " x ", base_t, " mm; cradle ", cr_w, " x ", cr_len, " x ", frame_h + (collar ? collar_t : 0),
         " mm; collar depth ", collar_depth, " mm; web between dongle holes ", web, " mm; trough ", trough_w, " mm; bay ", bay_d, " mm"));
