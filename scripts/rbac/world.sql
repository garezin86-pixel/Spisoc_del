\set ON_ERROR_STOP on
set client_min_messages=warning;
insert into workspaces (id,name,slug,is_active,created_at) values (2,'B','b',true,now());
-- 1 a_admin, 2 a_manager, 3 a_owner (обычный, владелец объектов), 4 a_other (обычный, посторонний), 5 b_admin, 6 b_user,
-- 7 platform_admin (компания A), 8 victim (обычный, цель для действий над пользователем)
insert into users (id,username,password_hash,role,is_active,login,workspace_id,must_change_password,totp_enabled,is_platform_admin) values
 (1,'a_admin','x','admin',true,'a_admin',1,false,false,false),(2,'a_manager','x','manager',true,'a_manager',1,false,false,false),
 (3,'a_owner','x','user',true,'a_owner',1,false,false,false),(4,'a_other','x','user',true,'a_other',1,false,false,false),
 (5,'b_admin','x','admin',true,'b_admin',2,false,false,false),(6,'b_user','x','user',true,'b_user',2,false,false,false),
 (7,'platform_admin','x','admin',true,'platform_admin',1,false,false,true),(8,'victim','x','user',true,'victim',1,false,false,false);
insert into groups (id,name,workspace_id) values (1,'Группа A',1),(2,'Группа B',2);
insert into user_group (user_id,group_id) values (3,1),(5,2);
insert into tags (id,name,color,workspace_id) values (1,'tagA','#111111',1),(2,'tagB','#222222',2);
insert into pipelines (id,workspace_id,name,created_at) values (1,1,'Воронка A',now()),(2,2,'Воронка B',now());
insert into stages (id,workspace_id,pipeline_id,name,position,kind,created_at) values
 (1,1,1,'Новая',1,'open',now()),(2,1,1,'Выиграна',2,'won',now()),(3,2,2,'Новая B',1,'open',now());
insert into clients (id,workspace_id,name,owner_id,created_at,updated_at,client_type,status,is_demo) values
 (1,1,'Клиент A',3,now(),now(),'company','active',false),(2,2,'Клиент B',5,now(),now(),'company','active',false);
insert into deals (id,workspace_id,client_id,stage_id,title,amount,owner_id,created_at,updated_at,position,currency) values
 (1,1,1,1,'Сделка A',1000,3,now(),now(),1,'RUB'),(2,2,2,3,'Сделка B',1000,5,now(),now(),1,'RUB');
insert into deal_items (id,workspace_id,deal_id,name,price,position,created_at,updated_at) values (1,1,1,'Позиция A',500,1,now(),now());
insert into interactions (id,workspace_id,client_id,type,occurred_at,summary,author_id,created_at,updated_at) values (1,1,1,'call',now(),'Звонок',3,now(),now());
insert into scheduled_events (id,workspace_id,client_id,type,title,starts_at,duration_minutes,assignee_id,status,created_by_id,created_at,updated_at) values
 (1,1,1,'call','Звонок A',now()+interval '1 day',30,3,'planned',3,now(),now());
-- задача 1: автор и исполнитель a_owner; задача 2: автор и исполнитель a_manager (a_owner к ней отношения не имеет); задача 3: компания B
insert into spisok_del (id,title,user_id,author_id,group_id,created_at,updated_at,reminder_sent,priority,status,recurrence_rule,workspace_id) values
 (1,'Задача владельца',3,3,1,now(),now(),false,'medium','todo','none',1),
 (2,'Задача менеджера',2,2,null,now(),now(),false,'medium','todo','none',1),
 (3,'Задача B',5,5,2,now(),now(),false,'medium','todo','none',2),
 (4,'Блокер',3,3,1,now(),now(),false,'medium','todo','none',1);
insert into comments (id,content,task_id,user_id,created_at,workspace_id) values (1,'Комментарий владельца',1,3,now(),1);
select setval(pg_get_serial_sequence('users','id'),100); select setval(pg_get_serial_sequence('spisok_del','id'),100);
select setval(pg_get_serial_sequence('clients','id'),100); select setval(pg_get_serial_sequence('deals','id'),100);
select setval(pg_get_serial_sequence('workspaces','id'),2); select setval(pg_get_serial_sequence('groups','id'),100);
select setval(pg_get_serial_sequence('tags','id'),100); select setval(pg_get_serial_sequence('pipelines','id'),100);
select setval(pg_get_serial_sequence('stages','id'),100); select setval(pg_get_serial_sequence('deal_items','id'),100);
select setval(pg_get_serial_sequence('interactions','id'),100); select setval(pg_get_serial_sequence('scheduled_events','id'),100);
select setval(pg_get_serial_sequence('comments','id'),100);
