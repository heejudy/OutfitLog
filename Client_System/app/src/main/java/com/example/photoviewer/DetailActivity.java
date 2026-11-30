package com.example.photoviewer;

import android.content.Intent;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;

import org.json.JSONException;
import org.json.JSONObject;

/**
 * 상세 화면 (시나리오 ⑥)
 *  - 앞·뒤 사진 크게, 옷 태그
 *  - F3: 최근 7일 안에 상·하의 종류·색상이 같은 기록이 있으면 "유사 코디 최근 착용" 박스와 그 기록 목록
 */
public class DetailActivity extends AppCompatActivity {

    public static final String EXTRA_ID = "outfit_id";
    private OutfitApi api;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_detail);
        api = new OutfitApi(new ImageCache(getApplicationContext()));

        int id = getIntent().getIntExtra(EXTRA_ID, -1);
        findViewById(R.id.btnBack).setOnClickListener(v -> finish());
        TextView status = findViewById(R.id.textDetailStatus);
        status.setText("불러오는 중...");

        // 요구조건 2-4/3.2: 이미지 1건 획득 API
        api.getJson(OutfitApi.SERVER + "/api_root/Post/" + id + "/", (json, err) -> {
            if (err != null) {
                status.setText("⚠ " + err);
                return;
            }
            try {
                show(Outfit.fromJson(new JSONObject(json)));
                status.setVisibility(View.GONE);
            } catch (JSONException e) {
                status.setText("JSON 오류: " + e.getMessage());
            }
        });
    }

    private void show(Outfit o) {
        ((TextView) findViewById(R.id.textDetailDate)).setText(Outfit.prettyDate(o.createdDate));
        ((TextView) findViewById(R.id.textDetailTitle)).setText(o.title);
        TextView label = findViewById(R.id.textDetailLabel);
        label.setText(o.outfitLabel);
        label.setVisibility(o.outfitLabel.isEmpty() ? View.GONE : View.VISIBLE);
        ((TextView) findViewById(R.id.textDetailTags)).setText(o.tagLine());
        load(findViewById(R.id.imageDetailFront), o.imageFront);
        load(findViewById(R.id.imageDetailBack), o.imageBack);

        View box = findViewById(R.id.similarBox);
        TextView none = findViewById(R.id.textNoSimilar);
        LinearLayout list = findViewById(R.id.similarList);
        list.removeAllViews();
        if (o.similar.isEmpty()) {
            box.setVisibility(View.GONE);
            none.setVisibility("ok".equals(o.tagStatus) ? View.VISIBLE : View.GONE);
            return;
        }
        box.setVisibility(View.VISIBLE);
        none.setVisibility(View.GONE);
        ((TextView) findViewById(R.id.textSimilarHead)).setText(
                "유사 코디 최근 착용 · 7일 안에 같은 조합 " + o.similar.size() + "회");
        for (Outfit.SimilarRef s : o.similar) {
            View row = LayoutInflater.from(this).inflate(R.layout.item_similar, list, false);
            ((TextView) row.findViewById(R.id.textSimilarDate)).setText(Outfit.prettyDate(s.createdDate));
            ((TextView) row.findViewById(R.id.textSimilarTitle)).setText(s.title);
            load(row.findViewById(R.id.imageSimilar), s.image);
            row.setOnClickListener(v -> {
                Intent i = new Intent(this, DetailActivity.class);
                i.putExtra(EXTRA_ID, s.id);
                startActivity(i);
            });
            list.addView(row);
        }
    }

    private void load(ImageView view, String url) {
        api.loadImage(url, (bmp, err) -> {
            if (bmp != null) view.setImageBitmap(bmp);
        });
    }
}
