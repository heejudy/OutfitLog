package com.example.photoviewer;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** 착장 기록 1건 (서버 Post JSON -> 객체). F1 앞·뒤 사진, F2 태그, F3 유사 코디 */
public class Outfit {

    public static class SimilarRef {
        public final int id;
        public final String createdDate;
        public final String title;
        public final String image;

        SimilarRef(JSONObject o) {
            id = o.optInt("id");
            createdDate = o.optString("created_date", "");
            title = o.optString("title", "");
            image = Outfit.str(o, "image");
        }
    }

    public int id;
    public String title;
    public String text;
    public String createdDate;
    public String imageFront;
    public String imageBack;
    public String tagStatus;
    public String outfitLabel;
    public final List<String> tags = new ArrayList<>();
    public final List<SimilarRef> similar = new ArrayList<>();

    static String str(JSONObject o, String key) {
        if (o.isNull(key)) return null;
        String v = o.optString(key, "");
        return v.isEmpty() ? null : v;
    }

    public static Outfit fromJson(JSONObject o) {
        Outfit p = new Outfit();
        p.id = o.optInt("id");
        p.title = o.optString("title", "");
        p.text = o.optString("text", "");
        p.createdDate = o.optString("created_date", "");
        p.imageFront = str(o, "image");
        p.imageBack = str(o, "image_back");
        p.tagStatus = o.optString("tag_status", "pending");
        p.outfitLabel = o.optString("outfit_label", "");
        JSONArray tags = o.optJSONArray("tags");
        if (tags != null) {
            for (int i = 0; i < tags.length(); i++) p.tags.add(tags.optString(i));
        }
        JSONArray sim = o.optJSONArray("similar_recent");
        if (sim != null) {
            for (int i = 0; i < sim.length(); i++) {
                JSONObject s = sim.optJSONObject(i);
                if (s != null) p.similar.add(new SimilarRef(s));
            }
        }
        return p;
    }

    public static List<Outfit> listFromJson(String json) throws org.json.JSONException {
        List<Outfit> list = new ArrayList<>();
        JSONArray arr = new JSONArray(json);
        for (int i = 0; i < arr.length(); i++) list.add(fromJson(arr.getJSONObject(i)));
        return list;
    }

    /** "2026-12-01T08:10:00+09:00" -> "12/01 (월) 08:10" */
    public static String prettyDate(String iso) {
        if (iso == null || iso.length() < 16) return iso == null ? "" : iso;
        try {
            java.text.SimpleDateFormat in = new java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm", java.util.Locale.KOREA);
            java.util.Date d = in.parse(iso.substring(0, 16));
            return new java.text.SimpleDateFormat("MM/dd (E) HH:mm", java.util.Locale.KOREA).format(d);
        } catch (java.text.ParseException e) {
            return iso.substring(0, 16).replace('T', ' ');
        }
    }

    public String tagLine() {
        if ("failed".equals(tagStatus)) return "태그 실패";
        if (!"ok".equals(tagStatus)) return "태그 대기";
        StringBuilder sb = new StringBuilder();
        for (String t : tags) sb.append('#').append(t).append(' ');
        return sb.toString().trim();
    }
}
