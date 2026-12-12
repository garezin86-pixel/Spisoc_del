-- Нагрузочные данные: ~105 тыс. задач, 102 тыс. клиентов, 100 тыс. сделок, 500 тыс. ячеек самостоятельной таблицы,
-- 400 тыс. взаимодействий. ОЧИЩАЕТ таблицы приложения: только для отдельной базы, собранной `alembic upgrade head`.
select current_database() !~ '(perf|test)' as bad \gset
\if :bad
\echo 'ОТКАЗ: seed.sql очищает таблицы; имя базы должно содержать perf или test (например, spisok_perf)'
\quit
\endif
\set ON_ERROR_STOP on
truncate clients, deals, spisok_del, task_tags, task_checklist_items, comments, user_custom_tables, user_custom_table_columns,
 user_custom_table_rows, user_custom_table_cells, tags, stages, pipelines, user_group, groups, users, audit_log restart identity cascade;
delete from workspaces where id=2;
set client_min_messages=warning;
select setseed(0.42);
insert into workspaces (id,name,slug,is_active,created_at) values (2,'other','other',true,now());
insert into users (id,username,password_hash,role,is_active,login,workspace_id,must_change_password,totp_enabled,is_platform_admin)
select i,'u'||i,'x',case when i=1 then 'admin' when i<=4 then 'manager' else 'user' end,true,'login'||i,case when i<=20 then 1 else 2 end,false,false,false from generate_series(1,25) i;
insert into groups (id,name,workspace_id) select i,'g'||i,case when i<=5 then 1 else 2 end from generate_series(1,7) i;
insert into user_group (user_id,group_id) select u, 1+((u+k) % 5) from generate_series(1,20) u, generate_series(0,1) k group by 1,2;
insert into user_group (user_id,group_id) select u, 6 from generate_series(21,25) u;
insert into tags (id,name,color,workspace_id) select i,'tag'||i,'#6b7280',1 from generate_series(1,20) i;
insert into pipelines (id,workspace_id,name,created_at) values (1,1,'main',now()),(2,2,'other',now());
insert into stages (id,workspace_id,pipeline_id,name,position,kind,created_at)
select i,1,1,'stage'||i,i,case when i=4 then 'won' when i=5 then 'lost' else 'open' end,now() from generate_series(1,5) i;

-- клиенты: 100 000 в основной компании и 2 000 в соседней
insert into clients (id,workspace_id,name,phone,email,address,notes,owner_id,created_at,updated_at,deleted_at,next_contact_at,client_type,status,is_demo)
select i,1,'Клиент '||i||' '||substr(md5(i::text),1,6),'+7'||(9000000000+i),'c'||i||'@example.com','Адрес '||(i%500),null,
 1+(i*7)%20, now()-random()*700*interval '1 day', now()-random()*30*interval '1 day',
 case when i%25=0 then now()-interval '3 days' end,
 case when i%4=0 then (current_date + ((random()*60)::int-30)) end,
 case when i%3=0 then 'company' else 'person' end,
 (array['active','active','active','inactive','blacklisted'])[1+i%5], false
from generate_series(1,100000) i;
insert into clients (id,workspace_id,name,owner_id,created_at,updated_at,client_type,status,is_demo)
select 100000+i,2,'Чужой клиент '||i,21+i%5,now(),now(),'person','active',false from generate_series(1,2000) i;

-- задачи: 100 000 + 5 000 в соседней компании
insert into spisok_del (id,title,description,user_id,author_id,group_id,deadline,created_at,updated_at,reminder_sent,deleted_at,priority,status,recurrence_rule,completed_at,workspace_id,client_id)
select i,'Задача '||i||' '||substr(md5(i::text),1,8),'Описание задачи '||i||' '||md5((i*3)::text),
 1+(i*7)%20, 1+(i*13)%20, case when i%5=0 then null else 1+i%5 end,
 case when i%5<>0 then now()+((random()*120)-60)*interval '1 day' end,
 now()-random()*365*interval '1 day', now()-random()*30*interval '1 day', false,
 case when i%20=0 then now()-interval '2 days' end,
 (array['low','medium','high','critical'])[1+i%4]::taskpriority,
 (array['backlog','todo','in_progress','review','done'])[1+i%5]::taskstatus,
 'none'::recurrencerule, case when i%5=4 then now()-interval '1 day' end, 1,
 case when i%3=0 then 1+(i*11)%100000 end
from generate_series(1,100000) i;
insert into spisok_del (id,title,user_id,author_id,group_id,created_at,updated_at,reminder_sent,priority,status,recurrence_rule,workspace_id)
select 100000+i,'Чужая задача '||i,21+i%5,21+(i+1)%5,6,now(),now(),false,'medium'::taskpriority,'todo'::taskstatus,'none'::recurrencerule,2 from generate_series(1,5000) i;
insert into task_tags (task_id,tag_id) select i,1+i%20 from generate_series(1,100000) i;
insert into task_tags (task_id,tag_id) select i,1+(i+7)%20 from generate_series(1,100000) i where i%2=0;
insert into task_checklist_items (task_id,title,is_done,order_index,workspace_id) select i,'Пункт '||k,(k=1),k,1 from generate_series(1,100000) i, generate_series(1,2) k where (i+k)%4<>0;
insert into comments (content,task_id,user_id,created_at,workspace_id) select 'Комментарий '||i,i,1+i%20,now()-random()*100*interval '1 day',1 from generate_series(1,100000) i where i%2=0;

-- сделки
insert into deals (id,workspace_id,client_id,stage_id,title,amount,owner_id,expected_close_date,created_at,updated_at,position,currency,deleted_at)
select i,1,1+(i*3)%100000,1+i%5,'Сделка '||i,(random()*500000)::numeric(14,2),1+(i*5)%20,current_date+((random()*90)::int-30),
 now()-random()*400*interval '1 day', now()-random()*20*interval '1 day', i, 'RUB', case when i%30=0 then now() end
from generate_series(1,100000) i;

-- самостоятельная таблица: 100 000 строк x 5 колонок = 500 000 ячеек
insert into user_custom_tables (id,workspace_id,name,visibility,owner_id,created_at,updated_at) values (1,1,'Нагрузочная таблица','workspace',1,now(),now());
insert into user_custom_table_columns (id,workspace_id,table_id,name,data_type,position,created_at,updated_at) values
 (1,1,1,'Название','text',1,now(),now()),(2,1,1,'Сумма','number',2,now(),now()),(3,1,1,'Дата','date',3,now(),now()),
 (4,1,1,'Оплачено','boolean',4,now(),now()),(5,1,1,'Категория','select',5,now(),now());
insert into user_custom_table_rows (id,workspace_id,table_id,created_by_id,created_at,updated_at,deleted_at)
select i,1,1,1+i%20,now()-random()*300*interval '1 day',now(),case when i%50=0 then now() end from generate_series(1,100000) i;
insert into user_custom_table_cells (workspace_id,row_id,column_id,value_text,value_number,value_date,value_bool,created_at,updated_at)
select 1,r,c,
 case when c=1 then 'Строка '||r||' '||substr(md5(r::text),1,6) when c=5 then (array['A','B','C','D'])[1+r%4] end,
 case when c=2 then (random()*100000)::numeric(14,2) end,
 case when c=3 then current_date-((random()*500)::int) end,
 case when c=4 then (r%3=0) end, now(), now()
from generate_series(1,100000) r, generate_series(1,5) c;

select setval(pg_get_serial_sequence('spisok_del','id'),105000);
select setval(pg_get_serial_sequence('clients','id'),102000);
select setval(pg_get_serial_sequence('deals','id'),100000);
select setval(pg_get_serial_sequence('users','id'),25);
select setval(pg_get_serial_sequence('workspaces','id'),2);
select setval(pg_get_serial_sequence('user_custom_table_rows','id'),100000);
select setval(pg_get_serial_sequence('user_custom_table_cells','id'),(select max(id) from user_custom_table_cells));
select setval(pg_get_serial_sequence('task_checklist_items','id'),(select max(id) from task_checklist_items));
select setval(pg_get_serial_sequence('comments','id'),(select max(id) from comments));
analyze;

-- взаимодействия клиентов (для колонки «Последний контакт»)
insert into interactions (workspace_id,client_id,type,occurred_at,summary,author_id,created_at,updated_at,deleted_at)
select 1, 1+(i*7)%100000, (array['call','email','meeting','note'])[1+i%4], now()-random()*500*interval '1 day', 'Контакт '||i, 1+i%20, now(), now(), case when i%40=0 then now() end
from generate_series(1,400000) i;
analyze;
