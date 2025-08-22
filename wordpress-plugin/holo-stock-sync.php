<?php
/**
 * Plugin Name: Holo Stock Sync
 * Plugin URI: https://github.com/YOUR_USERNAME/YOUR_REPO_NAME
 * Description: دریافت تغییر موجودی از نرم‌افزار حسابداری هلو و همسان‌سازی با ووکامرس
 * Version: 3.1.0
 * Author: YOUR_NAME
 * Author URI: https://your-website.com
 * License: MIT
 */

if ( ! defined('ABSPATH') ) exit;

//  تغییر کلیدی در اینجا 
add_action('rest_api_init', function () {
  register_rest_route('holo/v1', '/stock', [
    'methods'  => 'POST',
    'callback' => 'holo_handle_stock_change',
    'permission_callback' => 'holo_validate_api_token', 
  ]);
});


function holo_validate_api_token(WP_REST_Request $req) {

    $secure_token = get_option('holo_sync_api_token');

    if (empty($secure_token)) {
        return false;
    }

    $auth_header = $req->get_header('authorization') ?: '';
    $is_match = preg_match('/^Bearer\s+(.+)$/i', $auth_header, $matches);
    $provided_token = $is_match ? trim($matches[1]) : '';

    return hash_equals($secure_token, $provided_token);
}


function holo_add_settings_field() {
    add_settings_section(
        'holo_sync_section',
        'تنظیمات اتصال با هلو',
        null,
        'general'
    );
    add_settings_field(
        'holo_sync_api_token',
        'توکن امن API',
        'holo_token_field_html',
        'general',
        'holo_sync_section'
    );
    register_setting('general', 'holo_sync_api_token', 'sanitize_text_field');
}
add_action('admin_init', 'holo_add_settings_field');

function holo_token_field_html() {
    $token = get_option('holo_sync_api_token', '');
    echo '<input type="text" id="holo_sync_api_token" name="holo_sync_api_token" value="' . esc_attr($token) . '" size="50" />';
    echo '<p class="description">این توکن باید با API_TOKEN در فایل .env اسکریپت پایتون یکسان باشد.</p>';
}