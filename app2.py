# -*- coding: utf-8 -*-
"""
Created on Mon Nov  2 15:46:26 2026

@author: letuin
"""
# run-->configuration per file  --> 
# Runner : external terminal
# following  directory  :  ......pyworkspace

import streamlit as st
import sys
from streamlit.web import cli as stcli
import project_2 as pj2

@st.cache_data
def get_all_dataset():
    with st.spinner('데이터 세트를 구성 중입니다...'):   
        
        df_pecvd, df_waf, df_recipe=pj2.load_data()
        print('ok')
        
    return df_pecvd, df_waf, df_recipe

df_pecvd, df_waf, df_recipe=get_all_dataset()
    
# 1. 페이지 설정

st.set_page_config(page_title='letuin', layout='wide')

def main() :
    menus = ["1. (EDA) 데이터 탐색", "2. anova_pro", "3. menu3", "4. OLS"]
    menu=st.sidebar.radio("렛유인", menus)
    
    if menu == menus[0]:
        st.markdown(menu)        
        st.dataframe(df_pecvd)
        st.dataframe(df_waf)
        st.dataframe(df_recipe)
             
    elif menu == menus[1]:
        st.markdown(menu)      
        st.dataframe(pj2.anova_pro(df_waf,'Prerun1'))
    elif menu == menus[2]:
        st.markdown(menu)
        st.dataframe(pj2.cpk_pro(df_recipe, 0.03))  
        
    elif menu == menus[3]:
        st.markdown(menu)
        sel_target=['waf_cmean','waf_mean', 'waf_uniformity']
        chk_target = st.radio("target을 선택하세요:", sel_target, horizontal=True,index=0)
        chk_run = st.radio("recipe와 flow를 선택하세요:", ['recipe','flow'],
                           horizontal=True,index=0)
        
        cols_recipe = df_recipe.columns[1:7].tolist()+[chk_target]
        cols_flow = df_recipe.columns[7:13].tolist()+[chk_target]
        
        if chk_run == 'recipe':
            cols=cols_recipe
        else:
            cols=cols_flow
        cols=['WaferNo']+cols
        summary, df_result, coef_df = pj2.OLS_pro(df_recipe[cols], chk_target)
        st.dataframe(df_result)
        st.write(summary)
        
        
if __name__ == "__main__": # 전체(external terminal) 실행을 했나?
     if st.runtime.exists():
         main()
     else:
         sys.argv = ['streamlit', "run", sys.argv[0]]
         sys.exit(stcli.main())       
      