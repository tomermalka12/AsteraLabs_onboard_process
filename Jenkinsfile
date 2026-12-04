pipeline {
    agent any
    options { timestamps(); timeout(time: 15, unit: 'MINUTES') }
    parameters {
        string(name: 'APP_RUN_ID', defaultValue: '', description: 'Existing app run to observe. Leave empty for CI only.')
        string(name: 'APP_URL', defaultValue: 'http://127.0.0.1:8000', description: 'App URL reachable from this agent.')
    }
    stages {
        stage('Setup') {
            when { expression { !params.APP_RUN_ID?.trim() } }
            steps {
                dir('backend') {
                    sh '''
                    python3 -m venv .venv
                    . .venv/bin/activate
                    pip install -r requirements.txt
                    '''
                }
            }
        }
        stage('Lint') {
            when { expression { !params.APP_RUN_ID?.trim() } }
            steps {
                dir('backend') {
                    sh '. .venv/bin/activate && flake8 .'
                }
            }
        }
        stage('Test') {
            when { expression { !params.APP_RUN_ID?.trim() } }
            environment { BITBUCKET_TOKEN = credentials('bitbucket-token') }
            steps {
                dir('backend') {
                    sh '. .venv/bin/activate && python -m pytest --junitxml=report.xml --cov=app'
                }
            }
        }
        stage('Validate Run') {
            when { expression { params.APP_RUN_ID?.trim() } }
            steps {
                script {
                    if (!(params.APP_RUN_ID ==~ /[a-f0-9]{12}/)) {
                        error('APP_RUN_ID must be the 12-character ID returned by the app.')
                    }
                    currentBuild.displayName = "#${env.BUILD_NUMBER} - ${params.APP_RUN_ID}"
                }
                sh 'python3 ci/scripts/observe_run.py validate --app-url "$APP_URL" --run-id "$APP_RUN_ID"'
            }
        }
        stage('Observe Script') {
            when { expression { params.APP_RUN_ID?.trim() } }
            steps {
                sh 'python3 -u ci/scripts/observe_run.py watch --app-url "$APP_URL" --run-id "$APP_RUN_ID"'
            }
        }
        stage('Report Result') {
            when { expression { params.APP_RUN_ID?.trim() } }
            steps {
                sh 'python3 ci/scripts/observe_run.py report'
            }
        }
    }
    post {
        always {
            script {
                if (params.APP_RUN_ID?.trim()) {
                    archiveArtifacts artifacts: 'reports/app-run.json', allowEmptyArchive: true
                } else {
                    junit 'backend/report.xml'
                }
            }
        }
        failure { echo 'Build failed' }
        cleanup { cleanWs() }
    }
}
