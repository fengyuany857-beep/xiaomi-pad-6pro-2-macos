/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* The installer's pages. What they say and what follows comes from installer/tablet/setup.py, one JSON object per line:
 *   {"page":"list","title","text","note","status","back":true,"items":[{"id","title","text","kind":"main|danger|plain","bars":0-4,"lock":true}]}
 *   {"page":"share","title","text","button","total","value","least","most","taken"}     how Android and macOS share the storage, in GB
 *   {"page":"type","title","text","button","least","value","mask"}                      a password, or an address
 *   {"page":"work","title","text","percent","steps":[...],"step":n,"stop":true}         what is being done
 * The answer is one line: {"id":...}, {"value":...}, {"text":...}, {"id":"back"} or {"id":"stop"}. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ui.h"

#define BG lv_color_hex(0x0A0B0E)
#define CARD lv_color_hex(0x181A20)
#define PRESSED lv_color_hex(0x272C36)
#define FG lv_color_hex(0xF2F4F8)
#define MUTED lv_color_hex(0x9299A6)
#define ACCENT lv_color_hex(0xF5B971)
#define DANGER lv_color_hex(0xFF7A6B)
#define COLUMN 1880

static lv_font_t *title_font, *large_font, *text_font, *small_font;
static lv_obj_t *page, *bar, *percent, *detail;
static lv_obj_t *mac_part, *droid_part, *mac_size, *droid_size, *handle, *input, *go;
static char *work_key;
static int total, taken, least, most, value, step_size, android_least = 16;

static const char *str(const cJSON *j, const char *name)
{
    const char *s = cJSON_GetStringValue(cJSON_GetObjectItem(j, name));
    return s ? s : "";
}

static int num(const cJSON *j, const char *name)
{
    const cJSON *v = cJSON_GetObjectItem(j, name);
    return cJSON_IsNumber(v) ? v->valueint : 0;
}

static int yes(const cJSON *j, const char *name) { return cJSON_IsTrue(cJSON_GetObjectItem(j, name)); }

static lv_obj_t *label(lv_obj_t *parent, const char *text, lv_font_t *font, lv_color_t color)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_label_set_text(l, text);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, color, 0);
    lv_obj_set_style_text_line_space(l, 14, 0);
    return l;
}

static lv_obj_t *box(lv_obj_t *parent, int w, int h, lv_color_t color, int radius)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, color, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(o, radius, 0);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    return o;
}

static void say(const char *id)
{
    cJSON *answer = cJSON_CreateObject();
    cJSON_AddStringToObject(answer, "id", id);
    ui_send(answer);
}

/* One answer per page: a second tap while the next page is on its way counts for nothing. */
static void answered(void) { lv_obj_add_state(page, LV_STATE_USER_1); }
static int waiting(void) { return !lv_obj_has_state(page, LV_STATE_USER_1); }

static void chosen(lv_event_t *e)
{
    if (!waiting())
        return;
    answered();
    say(lv_event_get_user_data(e));
}

static void forget(lv_event_t *e) { free(lv_event_get_user_data(e)); }

static void on_tap(lv_obj_t *o, const char *id)
{
    char *copy = strdup(id);
    lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(o, chosen, LV_EVENT_CLICKED, copy);
    lv_obj_add_event_cb(o, forget, LV_EVENT_DELETE, copy);
    lv_obj_set_style_bg_color(o, PRESSED, LV_STATE_PRESSED);
}

/* The page's frame: a line of state above, the way back, title and text. The rest goes into the column this returns. */
static lv_obj_t *frame(const cJSON *j)
{
    lv_obj_t *old = page;
    page = box(NULL, SCREEN_W, SCREEN_H, BG, 0);
    lv_screen_load(page);
    if (old)
        lv_obj_delete(old);
    bar = percent = detail = mac_part = droid_part = mac_size = droid_size = handle = input = go = NULL;
    lv_obj_t *head = label(page, "小米平板 6 Pro · macOS 安装程序", small_font, MUTED);
    lv_obj_set_pos(head, 120, 84);
    lv_obj_t *state = label(page, str(j, "status"), small_font, MUTED);
    lv_obj_align(state, LV_ALIGN_TOP_RIGHT, -120, 84);
    if (yes(j, "back") || yes(j, "stop")) {
        lv_obj_t *b = box(page, 240, 112, CARD, 56);
        lv_obj_set_pos(b, 120, SCREEN_H - 112 - 100);
        lv_obj_center(label(b, yes(j, "back") ? "返回" : "停下", text_font, FG));
        on_tap(b, yes(j, "back") ? "back" : "stop");
    }
    lv_obj_t *column = box(page, COLUMN, SCREEN_H - 200 - 60, BG, 0);
    lv_obj_set_style_bg_opa(column, LV_OPA_TRANSP, 0);
    lv_obj_align(column, LV_ALIGN_TOP_MID, 0, 200);
    lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(column, 32, 0);
    label(column, str(j, "title"), title_font, FG);
    if (*str(j, "text") && strcmp(str(j, "page"), "work")) {
        lv_obj_t *t = label(column, str(j, "text"), text_font, MUTED);
        lv_obj_set_width(t, COLUMN);
        lv_obj_set_style_margin_bottom(t, 24, 0);
    }
    return column;
}

static void signal_bars(lv_obj_t *card, int bars)
{
    for (int i = 0; i < 4; i++) {
        lv_obj_t *b = box(card, 14, 18 + 12 * i, i < bars ? FG : lv_color_hex(0x3A3F4A), 4);
        lv_obj_align(b, LV_ALIGN_RIGHT_MID, -60 - 22 * (3 - i), (54 - (18 + 12 * i)) / 2);
    }
}

static void list_page(const cJSON *j)
{
    lv_obj_t *column = frame(j), *into = column;
    const cJSON *items = cJSON_GetObjectItem(j, "items"), *item;
    int small = yes(j, "small");
    if (small) {   /* many short lines: they scroll */
        lv_obj_t *list = box(column, COLUMN, 100, BG, 0);
        lv_obj_set_flex_grow(list, 1);
        lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(list, 16, 0);
        lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_set_scroll_dir(list, LV_DIR_VER);
        into = list;
    }
    cJSON_ArrayForEach(item, items) {
        const char *kind = str(item, "kind"), *text = str(item, "text");
        int main = !strcmp(kind, "main");
        lv_obj_t *card = box(into, COLUMN, small ? 124 : LV_SIZE_CONTENT, CARD, small ? 28 : 40);
        lv_obj_set_style_border_width(card, main ? 5 : 0, 0);
        lv_obj_set_style_border_color(card, ACCENT, 0);
        if (small) {
            lv_obj_t *name = label(card, str(item, "title"), text_font, FG);
            lv_label_set_long_mode(name, LV_LABEL_LONG_MODE_DOTS);
            lv_obj_set_width(name, COLUMN - 420);
            lv_obj_set_height(name, lv_font_get_line_height(text_font));
            lv_obj_align(name, LV_ALIGN_LEFT_MID, 56, 0);
            if (cJSON_HasObjectItem(item, "bars"))
                signal_bars(card, num(item, "bars"));
            if (*text)
                lv_obj_align(label(card, text, small_font, MUTED), LV_ALIGN_RIGHT_MID, -190, 0);
        } else {
            lv_obj_set_style_pad_hor(card, 64, 0);
            lv_obj_set_style_pad_ver(card, 38, 0);
            lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
            lv_obj_set_style_pad_row(card, 14, 0);
            label(card, str(item, "title"), large_font, !strcmp(kind, "danger") ? DANGER : main ? ACCENT : FG);
            if (*text)
                lv_obj_set_width(label(card, text, small_font, MUTED), COLUMN - 128);
        }
        on_tap(card, str(item, "id"));
    }
    if (*str(j, "note"))
        lv_obj_set_width(label(column, str(j, "note"), small_font, MUTED), COLUMN);
}

static lv_obj_t *button(lv_obj_t *parent, const char *text)
{
    lv_obj_t *b = box(parent, 520, 144, ACCENT, 72);
    lv_obj_center(label(b, text, large_font, BG));
    lv_obj_add_flag(b, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_bg_color(b, lv_color_hex(0xD79A50), LV_STATE_PRESSED);
    return b;
}

/* ---- how the storage is shared */
#define TRACK COLUMN
static void draw_share(void)
{
    int w = (int)((int64_t)TRACK * value / total);
    lv_obj_set_width(droid_part, w);
    lv_obj_set_width(mac_part, TRACK - w - 10);
    lv_obj_set_x(mac_part, w + 10);
    lv_obj_set_x(handle, w + 5 - 24);
    lv_label_set_text_fmt(droid_size, "%d GB", value);
    lv_label_set_text_fmt(mac_size, "%d GB", total - value);
}

static void set_share(int v)
{
    v = (v + step_size / 2) / step_size * step_size;
    value = v < least ? least : v > most ? most : v;
    /* Android needs at least 16 GB: in between, the slider snaps to 0 or 16 GB. */
    if (value > 0 && value < android_least)
        value = android_least <= most && value * 2 >= android_least ? android_least : 0;
    draw_share();
}

static void drag(lv_event_t *e)
{
    lv_point_t at;
    lv_area_t area;
    lv_indev_get_point(lv_indev_active(), &at);
    lv_obj_get_coords(lv_event_get_target_obj(e), &area);
    set_share((int)((int64_t)(at.x - area.x1) * total / TRACK));
}

static void preset(lv_event_t *e) { set_share((int)(intptr_t)lv_event_get_user_data(e)); }

static void share_done(lv_event_t *e)
{
    (void)e;
    if (!waiting())
        return;
    answered();
    cJSON *answer = cJSON_CreateObject();
    cJSON_AddNumberToObject(answer, "value", value);
    ui_send(answer);
}

static void share_page(const cJSON *j)
{
    lv_obj_t *column = frame(j);
    total = num(j, "total"), taken = num(j, "taken"), least = num(j, "least"), most = num(j, "most"), step_size = 1;
    android_least = num(j, "android_least") > 0 ? num(j, "android_least") : 16;
    if (total < 1)
        total = 1;
    lv_obj_t *names = box(column, COLUMN, 250, BG, 0);
    lv_obj_set_style_margin_top(names, 30, 0);
    lv_obj_align(label(names, "安卓", text_font, MUTED), LV_ALIGN_TOP_LEFT, 0, 0);
    lv_obj_align(label(names, "macOS", text_font, ACCENT), LV_ALIGN_TOP_RIGHT, 0, 0);
    droid_size = label(names, "", title_font, FG);
    lv_obj_align(droid_size, LV_ALIGN_TOP_LEFT, 0, 90);
    mac_size = label(names, "", title_font, ACCENT);
    lv_obj_align(mac_size, LV_ALIGN_TOP_RIGHT, 0, 90);
    lv_obj_t *track = box(column, TRACK, 200, BG, 0);
    lv_obj_add_flag(track, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_OVERFLOW_VISIBLE);
    lv_obj_add_event_cb(track, drag, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(track, drag, LV_EVENT_PRESSING, NULL);
    droid_part = box(track, 10, 100, lv_color_hex(0x59606E), 24);
    mac_part = box(track, 10, 100, ACCENT, 24);
    handle = box(track, 48, 160, FG, 24);
    lv_obj_set_y(droid_part, 50);
    lv_obj_set_y(mac_part, 50);
    lv_obj_set_y(handle, 20);
    lv_obj_remove_flag(droid_part, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_flag(mac_part, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_flag(handle, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_t *row = box(column, COLUMN, 144, BG, 0);
    static const int sizes[] = {0, 16, 32, 64, 128};
    int x = 0;
    for (unsigned i = 0; i < 5; i++) {
        if (sizes[i] < least || sizes[i] > most)
            continue;
        char text[24];
        snprintf(text, sizeof text, "%d GB", sizes[i]);
        lv_obj_t *b = box(row, 250, 116, CARD, 58);
        lv_obj_set_pos(b, x, 14);
        lv_obj_center(label(b, text, text_font, FG));
        lv_obj_add_flag(b, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_style_bg_color(b, PRESSED, LV_STATE_PRESSED);
        lv_obj_add_event_cb(b, preset, LV_EVENT_CLICKED, (void *)(intptr_t)sizes[i]);
        x += 262;
    }
    lv_obj_t *b = button(row, str(j, "button"));
    lv_obj_align(b, LV_ALIGN_RIGHT_MID, 0, 0);
    lv_obj_add_event_cb(b, share_done, LV_EVENT_CLICKED, NULL);
    if (*str(j, "note")) {
        lv_obj_t *n = label(column, str(j, "note"), small_font, MUTED);
        lv_obj_set_width(n, COLUMN);
        lv_obj_set_style_margin_top(n, 30, 0);
    }
    set_share(num(j, "value"));
}

/* ---- a password */
static void typed(lv_event_t *e)
{
    (void)e;
    if (!waiting() || (int)strlen(lv_textarea_get_text(input)) < least)
        return;
    answered();
    cJSON *answer = cJSON_CreateObject();
    cJSON_AddStringToObject(answer, "text", lv_textarea_get_text(input));
    ui_send(answer);
}

static void typing(lv_event_t *e)
{
    (void)e;
    int enough = (int)strlen(lv_textarea_get_text(input)) >= least;
    lv_obj_set_style_bg_opa(go, enough ? LV_OPA_COVER : LV_OPA_30, 0);
}

static void type_page(const cJSON *j)
{
    lv_obj_t *column = frame(j);
    least = num(j, "least");
    lv_obj_t *row = box(column, COLUMN, 160, BG, 0);
    input = lv_textarea_create(row);
    lv_obj_remove_style_all(input);
    lv_obj_set_size(input, COLUMN - 560, 144);
    lv_obj_set_style_bg_color(input, CARD, 0);
    lv_obj_set_style_bg_opa(input, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(input, 36, 0);
    lv_obj_set_style_pad_hor(input, 56, 0);
    lv_obj_set_style_pad_ver(input, (144 - lv_font_get_line_height(large_font)) / 2, 0);
    lv_obj_set_style_text_font(input, large_font, 0);
    lv_obj_set_style_text_color(input, FG, 0);
    lv_obj_set_style_border_width(input, 5, LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_obj_set_style_border_side(input, LV_BORDER_SIDE_LEFT, LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_obj_set_style_border_color(input, ACCENT, LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_textarea_set_one_line(input, true);
    lv_textarea_set_max_length(input, 63);
    if (yes(j, "mask")) {
        lv_textarea_set_password_mode(input, true);
        lv_textarea_set_password_bullet(input, "•");
    }
    lv_textarea_set_text(input, str(j, "value"));
    lv_obj_add_state(input, LV_STATE_FOCUSED);
    go = button(row, str(j, "button"));
    lv_obj_align(go, LV_ALIGN_TOP_RIGHT, 0, 0);
    lv_obj_add_event_cb(go, typed, LV_EVENT_CLICKED, NULL);
    lv_obj_add_event_cb(input, typing, LV_EVENT_VALUE_CHANGED, NULL);
    typing(NULL);
    lv_obj_t *keys = lv_keyboard_create(page);
    lv_obj_remove_style_all(keys);
    lv_obj_set_size(keys, 2560, 860);
    lv_obj_align(keys, LV_ALIGN_BOTTOM_MID, 0, -240);
    lv_obj_set_style_pad_gap(keys, 18, 0);
    lv_obj_set_style_text_font(keys, large_font, LV_PART_ITEMS);
    lv_obj_set_style_text_color(keys, FG, LV_PART_ITEMS);
    lv_obj_set_style_bg_color(keys, CARD, LV_PART_ITEMS);
    lv_obj_set_style_bg_opa(keys, LV_OPA_COVER, LV_PART_ITEMS);
    lv_obj_set_style_bg_color(keys, lv_color_hex(0x59606E), LV_PART_ITEMS | LV_STATE_PRESSED);
    lv_obj_set_style_radius(keys, 24, LV_PART_ITEMS);
    static const char *const low[] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", LV_SYMBOL_BACKSPACE, "\n",
                                      "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "\n",
                                      "ABC", "a", "s", "d", "f", "g", "h", "j", "k", "l", "\n",
                                      "1#", "z", "x", "c", "v", "b", "n", "m", ",", ".", "\n", "-", "_", " ", "@", ":", ""};
    static const char *const up[] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", LV_SYMBOL_BACKSPACE, "\n",
                                     "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "\n",
                                     "abc", "A", "S", "D", "F", "G", "H", "J", "K", "L", "\n",
                                     "1#", "Z", "X", "C", "V", "B", "N", "M", ",", ".", "\n", "-", "_", " ", "@", ":", ""};
    static const char *const other[] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", LV_SYMBOL_BACKSPACE, "\n",
                                        "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "\n",
                                        "abc", "-", "_", "=", "+", "[", "]", "{", "}", "|", "\n",
                                        "abc", "\\", ";", ":", "'", "\"", "<", ">", "?", "/", "\n", ",", ".", " ", "~", "`", ""};
    static lv_buttonmatrix_ctrl_t ctrl[46];
    for (unsigned i = 0; i < 46; i++)
        ctrl[i] = LV_BUTTONMATRIX_CTRL_WIDTH_1;
    ctrl[10] = LV_BUTTONMATRIX_CTRL_WIDTH_2;
    ctrl[43] = LV_BUTTONMATRIX_CTRL_WIDTH_6;
    lv_keyboard_set_map(keys, LV_KEYBOARD_MODE_TEXT_LOWER, low, ctrl);
    lv_keyboard_set_map(keys, LV_KEYBOARD_MODE_TEXT_UPPER, up, ctrl);
    lv_keyboard_set_map(keys, LV_KEYBOARD_MODE_SPECIAL, other, ctrl);
    lv_keyboard_set_textarea(keys, input);
}

/* ---- what is being done */
static void work_page(const cJSON *j)
{
    const cJSON *steps = cJSON_GetObjectItem(j, "steps"), *one;
    char *key = cJSON_PrintUnformatted(steps);
    char *whole = malloc(strlen(key) + 16);
    int now = num(j, "step"), done = num(j, "percent"), i = 0;
    sprintf(whole, "%d%s", now, key);
    free(key);
    if (!bar || !work_key || strcmp(work_key, whole)) {
        lv_obj_t *column = frame(j);
        lv_obj_t *list = box(column, COLUMN, LV_SIZE_CONTENT, BG, 0);
        lv_obj_set_style_margin_ver(list, 40, 0);
        lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(list, 34, 0);
        cJSON_ArrayForEach(one, steps) {
            lv_obj_t *row = box(list, COLUMN, 84, BG, 0);
            lv_obj_t *dot = box(row, 28, 28, i < now ? FG : i == now ? ACCENT : lv_color_hex(0x3A3F4A), 14);
            lv_obj_align(dot, LV_ALIGN_LEFT_MID, 0, 0);
            lv_obj_t *l = label(row, cJSON_GetStringValue(one), large_font, i < now ? FG : i == now ? ACCENT : MUTED);
            lv_obj_align(l, LV_ALIGN_LEFT_MID, 76, 0);
            i++;
        }
        lv_obj_t *track = box(column, COLUMN, 24, CARD, 12);
        bar = box(track, 24, 24, ACCENT, 12);
        lv_obj_t *below = box(column, COLUMN, 70, BG, 0);
        percent = label(below, "", text_font, FG);
        detail = label(below, "", text_font, MUTED);
        if (*str(j, "note")) {
            lv_obj_t *n = label(column, str(j, "note"), small_font, MUTED);
            lv_obj_set_width(n, COLUMN);
            lv_obj_set_style_margin_top(n, 40, 0);
        }
    }
    free(work_key);
    work_key = whole;
    done = done < 0 ? 0 : done > 100 ? 100 : done;
    lv_obj_set_width(bar, done * COLUMN / 100 < 24 ? 24 : done * COLUMN / 100);
    lv_label_set_text_fmt(percent, "%d%%", done);
    lv_obj_align(percent, LV_ALIGN_LEFT_MID, 0, 0);
    lv_label_set_text(detail, str(j, "text"));
    lv_obj_align(detail, LV_ALIGN_RIGHT_MID, 0, 0);
}

void ui_show(cJSON *j)
{
    const char *kind = str(j, "page");
    if (!strcmp(kind, "list"))
        list_page(j);
    else if (!strcmp(kind, "share"))
        share_page(j);
    else if (!strcmp(kind, "type"))
        type_page(j);
    else if (!strcmp(kind, "work"))
        work_page(j);
    else
        fprintf(stderr, "no page \"%s\"\n", kind);
    cJSON_Delete(j);
}

static lv_obj_t *find(lv_obj_t *o, const char *text)
{
    if (lv_obj_check_type(o, &lv_label_class) && !strcmp(lv_label_get_text(o), text))
        return o;
    for (uint32_t i = 0; i < lv_obj_get_child_count(o); i++) {
        lv_obj_t *found = find(lv_obj_get_child(o, (int32_t)i), text);
        if (found)
            return found;
    }
    return NULL;
}

void ui_input(const char *text)
{
    if (input)
        lv_textarea_set_text(input, text);
}

int ui_locate(const char *text, lv_point_t *at)
{
    lv_obj_update_layout(page);
    lv_obj_t *o = find(page, text);
    if (!o)
        return 0;
    lv_area_t a;
    lv_obj_get_coords(o, &a);
    at->x = (a.x1 + a.x2) / 2;
    at->y = (a.y1 + a.y2) / 2;
    return 1;
}

int ui_init(const char *path)
{
    FILE *f = path ? fopen(path, "rb") : NULL;
    if (!f) {
        fprintf(stderr, "no font\n");
        return 1;
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    rewind(f);
    void *data = malloc((size_t)size);   /* stays: the fonts read from it */
    if (!data || fread(data, 1, (size_t)size, f) != (size_t)size)
        return 1;
    fclose(f);
    lv_font_t **fonts[] = {&title_font, &large_font, &text_font, &small_font};
    static const int sizes[] = {100, 60, 48, 40};
    for (int i = 0; i < 4; i++) {
        *fonts[i] = lv_tiny_ttf_create_data(data, (size_t)size, sizes[i]);
        if (!*fonts[i]) {
            fprintf(stderr, "the font cannot be read\n");
            return 1;
        }
        (*fonts[i])->fallback = &lv_font_montserrat_48;   /* the keyboard's symbols */
    }
    return 0;
}
