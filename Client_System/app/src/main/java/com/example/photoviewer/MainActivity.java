package com.example.photoviewer;

import android.app.DatePickerDialog;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Calendar;
import java.util.List;
import java.util.Locale;

/**
 * 홈 화면 (시나리오 ④ ⑤)
 *  - 날짜별 착장 카드 목록 (앞·뒤 사진 + 태그 + "유사 코디 최근 착용" 배지)
 *  - F3 태그 검색(서버 ?tag=), 날짜 검색(서버 ?date=), 자주 쓴 태그 바로가기
 *  - 공통과제2 편의 기능: 마지막 전체 목록을 캐시에 저장해 오프라인에서도 표시
 */
public class MainActivity extends AppCompatActivity {

    private EditText editTag;
    private Button btnDate;
    private TextView textStatus;
    private LinearLayout tagChips;
    private OutfitAdapter adapter;
    private OutfitApi api;
    private ImageCache imageCache;

    private String queryTag = "";
    private String queryDate = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        imageCache = new ImageCache(getApplicationContext());
        api = new OutfitApi(imageCache);

        editTag = findViewById(R.id.editTag);
        btnDate = findViewById(R.id.btnDate);
        textStatus = findViewById(R.id.textStatus);
        tagChips = findViewById(R.id.tagChips);

        RecyclerView rv = findViewById(R.id.recyclerView);
        rv.setLayoutManager(new LinearLayoutManager(this));
        adapter = new OutfitAdapter(api);
        rv.setAdapter(adapter);

        findViewById(R.id.btnSync).setOnClickListener(v -> load());
        findViewById(R.id.btnSearch).setOnClickListener(v -> search());
        findViewById(R.id.btnReset).setOnClickListener(v -> {
            editTag.setText("");
            queryTag = "";
            queryDate = "";
            btnDate.setText("날짜");
            load();
        });
        btnDate.setOnClickListener(v -> pickDate());
        editTag.setOnEditorActionListener((TextView tv, int actionId, KeyEvent e) -> {
            if (actionId == EditorInfo.IME_ACTION_SEARCH) {
                search();
                return true;
            }
            return false;
        });

        showCached();
        load();
    }

    @Override
    protected void onResume() {
        super.onResume();
        loadTagChips();
    }

    private void search() {
        queryTag = editTag.getText().toString().trim();
        load();
    }

    private void pickDate() {
        Calendar c = Calendar.getInstance();
        new DatePickerDialog(this, (view, y, m, d) -> {
            queryDate = String.format(Locale.KOREA, "%04d-%02d-%02d", y, m + 1, d);
            btnDate.setText(queryDate.substring(5));
            load();
        }, c.get(Calendar.YEAR), c.get(Calendar.MONTH), c.get(Calendar.DAY_OF_MONTH)).show();
    }

    private boolean isFiltered() {
        return !queryTag.isEmpty() || !queryDate.isEmpty();
    }

    /** 목록 API 호출 (요구조건 3.2) */
    private void load() {
        textStatus.setText("불러오는 중...");
        api.getJson(OutfitApi.listUrl(queryTag, queryDate), (json, err) -> {
            if (err != null) {
                textStatus.setText("⚠ " + err + (isFiltered() ? "" : " - 저장된 목록 표시"));
                if (!isFiltered()) showCached();
                return;
            }
            try {
                List<Outfit> list = Outfit.listFromJson(json);
                adapter.setItems(list);
                if (!isFiltered()) imageCache.savePostsJson(json);
                int similar = 0;
                for (Outfit o : list) if (!o.similar.isEmpty()) similar++;
                String cond = (queryTag.isEmpty() ? "" : "#" + queryTag + " ")
                        + (queryDate.isEmpty() ? "" : queryDate + " ");
                textStatus.setText(cond + "착장 " + list.size() + "개"
                        + (similar > 0 ? " · 유사 코디 최근 착용 " + similar + "개" : ""));
            } catch (JSONException e) {
                textStatus.setText("JSON 오류: " + e.getMessage());
            }
        });
    }

    private void showCached() {
        String json = imageCache.loadPostsJson();
        if (json == null) return;
        try {
            adapter.setItems(Outfit.listFromJson(json));
        } catch (JSONException ignored) {
        }
    }

    /** 자주 입은 태그 바로가기 (시나리오 ⑤ "청바지" 태그로 모아 보기) */
    private void loadTagChips() {
        api.getJson(OutfitApi.SERVER + "/api_root/Post/tags/", (json, err) -> {
            if (json == null) return;
            tagChips.removeAllViews();
            try {
                JSONArray arr = new JSONArray(json);
                for (int i = 0; i < Math.min(arr.length(), 12); i++) {
                    JSONObject t = arr.getJSONObject(i);
                    String tag = t.getString("tag");
                    Button b = new Button(this, null, android.R.attr.borderlessButtonStyle);
                    b.setAllCaps(false);
                    b.setText("#" + tag + " " + t.getInt("count"));
                    b.setOnClickListener(v -> {
                        editTag.setText(tag);
                        search();
                    });
                    tagChips.addView(b);
                }
            } catch (JSONException ignored) {
            }
            tagChips.setVisibility(tagChips.getChildCount() > 0 ? View.VISIBLE : View.GONE);
        });
    }
}
