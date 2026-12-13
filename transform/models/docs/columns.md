{# Shared column descriptions, referenced as {{ doc('col_<name>') }} in the model yml files. #}

{% docs col__loaded_at %}
When the row was loaded into RAW. Drives the incremental load of fct_bookings.
{% enddocs %}

{% docs col__source_file %}
S3 key of the daily file this row came from. Use it with _source_file_row_number to find the source line.
{% enddocs %}

{% docs col__source_file_row_number %}
Line number of the row within _source_file.
{% enddocs %}

{% docs col_adr_eur %}
Average daily rate in EUR: lodging revenue / nights, as reported by the hotel.
{% enddocs %}

{% docs col_adr_eur_agg %}
Average daily rate: room revenue / room nights sold, in EUR.
{% enddocs %}

{% docs col_adr_thb %}
Average daily rate: room revenue / room nights sold, in THB.
{% enddocs %}

{% docs col_adults %}
Number of adults.
{% enddocs %}

{% docs col_agent_id %}
ID of the travel agency that made the booking. NULL if none.
{% enddocs %}

{% docs col_arrival_date %}
Date the guest was due to arrive. The pipeline loads one arrival date per daily run.
{% enddocs %}

{% docs col_arrival_month %}
First day of the arrival month.
{% enddocs %}

{% docs col_assigned_room_type %}
Room type actually given (anonymised code).
{% enddocs %}

{% docs col_avg_lead_time_days %}
Average days between booking and arrival.
{% enddocs %}

{% docs col_babies %}
Number of babies.
{% enddocs %}

{% docs col_booking_changes %}
Number of changes made to the booking before check-in or cancellation.
{% enddocs %}

{% docs col_booking_line_id %}
Hash of source file + row number. Stable across re-loads.
{% enddocs %}

{% docs col_bookings %}
Booking rows in the group, duplicates included.
{% enddocs %}

{% docs col_bookings_all %}
All booking rows for the day, duplicates included.
{% enddocs %}

{% docs col_bookings_canceled %}
Canceled bookings (including no-shows).
{% enddocs %}

{% docs col_bookings_distinct %}
Bookings counting each group of identical rows once.
{% enddocs %}

{% docs col_canceled %}
Canceled bookings (including no-shows).
{% enddocs %}

{% docs col_cancellation_rate %}
Canceled / all bookings, 0 to 1.
{% enddocs %}

{% docs col_children %}
Number of children. NULL where the source had 'NA'.
{% enddocs %}

{% docs col_company_id %}
ID of the company that made or pays for the booking. NULL if none.
{% enddocs %}

{% docs col_country %}
Country of the hotel (both are in Portugal).
{% enddocs %}

{% docs col_country_code %}
Guest's country, ISO 3166-1 alpha-3. NULL where the source had 'NULL'.
{% enddocs %}

{% docs col_customer_type %}
Transient, Transient-Party, Contract or Group.
{% enddocs %}

{% docs col_day_name_short %}
Day name, e.g. Mon.
{% enddocs %}

{% docs col_day_of_week_iso %}
ISO day of week: 1 = Monday, 7 = Sunday.
{% enddocs %}

{% docs col_days_in_waiting_list %}
Days the booking was on the waiting list before it was confirmed.
{% enddocs %}

{% docs col_deposit_type %}
No Deposit, Non Refund or Refundable.
{% enddocs %}

{% docs col_distribution_channel %}
Booking channel, e.g. TA/TO (travel agents / tour operators), Direct, Corporate.
{% enddocs %}

{% docs col_duplicate_rank %}
Position within a group of identical rows (1 = first by source file and row).
{% enddocs %}

{% docs col_eur_to_thb %}
EUR->THB rate used (ECB reference rate for the arrival date, or the last one published before it).
{% enddocs %}

{% docs col_eur_to_usd %}
EUR->USD rate used (ECB reference rate for the arrival date, or the last one published before it).
{% enddocs %}

{% docs col_guests_arrived %}
Guests in bookings that were not canceled.
{% enddocs %}

{% docs col_hotel_key %}
Foreign key to dim_hotel.
{% enddocs %}

{% docs col_hotel_name %}
'City Hotel' or 'Resort Hotel'.
{% enddocs %}

{% docs col_hotel_type %}
'City' or 'Resort'.
{% enddocs %}

{% docs col_is_canceled %}
True if the booking was canceled (by the guest or as a no-show).
{% enddocs %}

{% docs col_is_company_booking %}
True if company_id is set.
{% enddocs %}

{% docs col_is_repeated_guest %}
True if the guest had stayed before.
{% enddocs %}

{% docs col_is_room_changed %}
True if assigned_room_type differs from reserved_room_type.
{% enddocs %}

{% docs col_is_weekend %}
True for Saturday and Sunday.
{% enddocs %}

{% docs col_lead_time_days %}
Days between booking and arrival date.
{% enddocs %}

{% docs col_lead_time_days_sum %}
Sum of lead_time_days over all bookings in the row. Average lead time = SUM(lead_time_days_sum) / SUM(bookings).
{% enddocs %}

{% docs col_market_segment %}
Market segment, e.g. Online TA, Offline TA/TO, Direct, Groups, Corporate.
{% enddocs %}

{% docs col_meal_plan %}
BB (bed & breakfast), HB (half board), FB (full board), SC (no meal; the source's 'Undefined' is mapped to SC).
{% enddocs %}

{% docs col_month %}
Month number, 1 to 12.
{% enddocs %}

{% docs col_month_name_short %}
Month name, e.g. Jan.
{% enddocs %}

{% docs col_month_start %}
First day of the month.
{% enddocs %}

{% docs col_no_shows %}
Bookings with reservation_status = 'No-Show'.
{% enddocs %}

{% docs col_previous_bookings_not_canceled %}
Bookings this guest kept before this one.
{% enddocs %}

{% docs col_previous_cancellations %}
Bookings this guest canceled before this one.
{% enddocs %}

{% docs col_quarantine_reason %}
Why the row was held back: negative_adr, adr_outlier (ADR above var adr_outlier_threshold) or zero_guests.
{% enddocs %}

{% docs col_quarter %}
Calendar quarter, 1 to 4.
{% enddocs %}

{% docs col_required_car_parking_spaces %}
Car parking spaces requested.
{% enddocs %}

{% docs col_reservation_status %}
Final status: Check-Out, Canceled or No-Show.
{% enddocs %}

{% docs col_reservation_status_date %}
Date of the last status change (check-out, cancellation or no-show).
{% enddocs %}

{% docs col_reserved_room_type %}
Room type booked (anonymised code).
{% enddocs %}

{% docs col_room_nights_sold %}
Nights of stays that were not canceled.
{% enddocs %}

{% docs col_room_revenue_eur_agg %}
Room revenue of stays that happened, in EUR.
{% enddocs %}

{% docs col_room_revenue_thb_agg %}
Room revenue in THB (converted per booking at the arrival date's rate).
{% enddocs %}

{% docs col_room_revenue_usd %}
room_revenue_eur converted at the arrival date's EUR->USD rate.
{% enddocs %}

{% docs col_room_revenue_usd_agg %}
Room revenue in USD (converted per booking at the arrival date's rate).
{% enddocs %}

{% docs col_total_guests %}
adults + children + babies (missing children counted as 0).
{% enddocs %}

{% docs col_total_nights %}
weekend_nights + week_nights.
{% enddocs %}

{% docs col_total_special_requests %}
Special requests made (e.g. twin bed, high floor).
{% enddocs %}

{% docs col_used_carried_forward_fx_rate %}
True if the day used a carried-forward FX rate (weekend or ECB holiday).
{% enddocs %}

{% docs col_week_nights %}
Monday to Friday nights booked.
{% enddocs %}

{% docs col_week_of_year %}
Week of the year.
{% enddocs %}

{% docs col_weekend_nights %}
Saturday and Sunday nights booked.
{% enddocs %}

{% docs col_year %}
Calendar year.
{% enddocs %}
