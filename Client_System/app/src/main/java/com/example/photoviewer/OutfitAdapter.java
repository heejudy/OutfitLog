package com.example.photoviewer;

import android.content.Intent;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import java.util.ArrayList;
import java.util.List;

/** 요구조건 3.1 Image list view: 날짜별 착장 카드 (앞·뒤 사진 + 태그 + 유사 코디 배지) */
public class OutfitAdapter extends RecyclerView.Adapter<OutfitAdapter.Holder> {

    private final List<Outfit> items = new ArrayList<>();
    private final OutfitApi api;

    public OutfitAdapter(OutfitApi api) {
        this.api = api;
    }

    public void setItems(List<Outfit> list) {
        items.clear();
        items.addAll(list);
        notifyDataSetChanged();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final TextView date, title, tags, badge;
        final ImageView front, back;

        Holder(View v) {
            super(v);
            date = v.findViewById(R.id.textDate);
            title = v.findViewById(R.id.textTitle);
            tags = v.findViewById(R.id.textTags);
            badge = v.findViewById(R.id.textSimilarBadge);
            front = v.findViewById(R.id.imageFront);
            back = v.findViewById(R.id.imageBack);
        }
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View v = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_outfit, parent, false);
        return new Holder(v);
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Outfit o = items.get(position);
        h.date.setText(Outfit.prettyDate(o.createdDate));
        h.title.setText(o.outfitLabel.isEmpty() ? o.title : o.outfitLabel);
        h.tags.setText(o.tagLine());
        h.badge.setVisibility(o.similar.isEmpty() ? View.GONE : View.VISIBLE);
        bind(h.front, o.imageFront);
        bind(h.back, o.imageBack);
        h.itemView.setOnClickListener(v -> {
            Intent i = new Intent(v.getContext(), DetailActivity.class);
            i.putExtra(DetailActivity.EXTRA_ID, o.id);
            v.getContext().startActivity(i);
        });
    }

    /** 스크롤로 뷰가 재사용될 때 다른 사진이 들어가지 않도록 tag 로 확인 */
    private void bind(ImageView view, String url) {
        view.setImageDrawable(null);
        view.setTag(url);
        if (url == null) return;
        api.loadImage(url, (bmp, err) -> {
            if (bmp != null && url.equals(view.getTag())) view.setImageBitmap(bmp);
        });
    }

    @Override
    public int getItemCount() {
        return items.size();
    }
}
