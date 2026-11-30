package com.example.photoviewer;

import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 요구조건 3.2: 이미지 목록·획득 REST API 사용 (Token 인증).
 *  - GET /api_root/Post/?tag=&date=   목록 (F3 검색)
 *  - GET /api_root/Post/{id}/         1건 (F3 유사 코디 포함)
 *  - GET /api_root/Post/tags/         태그 목록
 *  - 이미지: 공통과제2 ImageCache(메모리+디스크) 재사용
 */
public class OutfitApi {

    public interface Callback<T> {
        void onResult(T result, String error);
    }

    public static final String SERVER = BuildConfig.SERVER_URL;
    private static final String TOKEN = BuildConfig.DJANGO_API_TOKEN;
    private static final String TAG = "OutfitApi";

    private static final ExecutorService IO = Executors.newFixedThreadPool(4);
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    private final ImageCache cache;

    public OutfitApi(ImageCache cache) {
        this.cache = cache;
    }

    public static String listUrl(String tag, String date) {
        Uri.Builder b = Uri.parse(SERVER + "/api_root/Post/").buildUpon();
        if (tag != null && !tag.trim().isEmpty()) b.appendQueryParameter("tag", tag.trim());
        if (date != null && !date.isEmpty()) b.appendQueryParameter("date", date);
        return b.build().toString();
    }

    public void getJson(String url, Callback<String> cb) {
        IO.execute(() -> {
            String body = null, err = null;
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(url).openConnection();
                conn.setRequestProperty("Authorization", "Token " + TOKEN);
                conn.setRequestProperty("Accept", "application/json");
                conn.setConnectTimeout(10000);
                conn.setReadTimeout(15000);
                int code = conn.getResponseCode();
                if (code == HttpURLConnection.HTTP_OK) {
                    try (InputStream is = conn.getInputStream()) {
                        body = new String(readAll(is), StandardCharsets.UTF_8);
                    }
                } else {
                    err = "HTTP " + code + (code == 401 || code == 403 ? " (토큰 확인)" : "");
                }
            } catch (IOException e) {
                err = "서버 연결 실패: " + e.getClass().getSimpleName();
                Log.e(TAG, "GET " + url, e);
            } finally {
                if (conn != null) conn.disconnect();
            }
            final String b = body, e = err;
            MAIN.post(() -> cb.onResult(b, e));
        });
    }

    /** 서버가 준 이미지 URL 에서 경로(/media/...)만 취해 SERVER 에 붙임 (http/https 혼동 방지, 캐시 키) */
    private static String pathOf(String imageUrl) {
        try {
            return new URL(new URL(SERVER), imageUrl).getFile();
        } catch (IOException e) {
            return null;
        }
    }

    public void loadImage(String imageUrl, Callback<Bitmap> cb) {
        if (imageUrl == null) {
            cb.onResult(null, "이미지 없음");
            return;
        }
        final String path = pathOf(imageUrl);
        if (path == null) {
            cb.onResult(null, "잘못된 URL");
            return;
        }
        IO.execute(() -> {
            Bitmap bmp = cache.get(path);
            if (bmp == null) {
                HttpURLConnection conn = null;
                try {
                    conn = (HttpURLConnection) new URL(SERVER + path).openConnection();
                    conn.setRequestProperty("Authorization", "Token " + TOKEN);
                    conn.setConnectTimeout(10000);
                    conn.setReadTimeout(15000);
                    try (InputStream is = conn.getInputStream()) {
                        bmp = cache.put(path, readAll(is));
                    }
                } catch (IOException e) {
                    Log.e(TAG, "이미지 " + path, e);
                } finally {
                    if (conn != null) conn.disconnect();
                }
            }
            final Bitmap b = bmp;
            MAIN.post(() -> cb.onResult(b, b == null ? "이미지 로드 실패" : null));
        });
    }

    static byte[] readAll(InputStream is) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = is.read(buf)) != -1) bos.write(buf, 0, n);
        return bos.toByteArray();
    }
}
