from django.contrib import admin
from .models import Post


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'created_date', 'top_color', 'top_type',
                    'bottom_color', 'bottom_type', 'outer_type', 'tag_status')
    list_filter = ('tag_status', 'top_type', 'bottom_type')
    search_fields = ('title', 'text', 'uid')
